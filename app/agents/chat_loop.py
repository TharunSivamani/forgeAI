from __future__ import annotations

import asyncio
import base64
import json
import mimetypes
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.agents.errors import ChatBusy, ChatCancelled
from app.agents.prompt import build_system_prompt
from app.core.config import settings
from app.core.logger import logger
from app.kernel.kernel import ExecutionKernel
from app.llm.base import LLMResponse, StreamDelta
from app.llm.router import llm_router
from app.runtime.events import event_bus
from app.schemas.tool_result import ToolResult
from app.storage.db import storage
from app.storage.paths import paths
from app.tools.context import session_context_scope
from app.tools.loader import load_plugins, registry

_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff"}
_QUEUE_MAXSIZE = 10_000
_TOOL_RESULT_MAX_CHARS = 8000
_CHARS_PER_TOKEN = 4
_TOKENS_PER_IMAGE = 1000
_COMPACT_MAX_CHARS = 60_000
_MAX_CACHED_IMAGE_BYTES = 5_000_000


@lru_cache(maxsize=8)
def _encode_cached(path: str, mtime_ns: int, size: int) -> str:  # noqa: ARG001
    """Base64 of a file; mtime and size are part of the key so edits invalidate it."""
    return base64.b64encode(Path(path).read_bytes()).decode("ascii")


def _encode_file(path: str, mtime_ns: int, size: int) -> str:
    # Large images are not cached, so the cache stays under about 50 MB.
    encode = _encode_cached if size <= _MAX_CACHED_IMAGE_BYTES else _encode_cached.__wrapped__
    return encode(path, mtime_ns, size)


def _estimate_tokens(message: dict[str, Any]) -> int:
    chars = len(message.get("content") or "") + len(message.get("thinking") or "")
    if message.get("tool_calls"):
        chars += len(json.dumps(message["tool_calls"]))
    return chars // _CHARS_PER_TOKEN + _TOKENS_PER_IMAGE * len(message.get("images") or [])


def _trim_history(messages: list[dict[str, Any]], budget: int) -> list[dict[str, Any]]:
    """
    Drop the oldest whole turns until the history fits the budget.

    Cuts only at user messages, so a tool call is never separated from its
    result. The latest turn is always kept.
    """
    sizes = [_estimate_tokens(message) for message in messages]
    total = sum(sizes)
    start = 0
    for index, message in enumerate(messages):
        if total <= budget:
            break
        if index and message["role"] == "user":
            total -= sum(sizes[start:index])
            start = index
    return messages[start:]


def _serialize_result(result: ToolResult) -> str:
    """JSON for history, shortening long fields so it stays valid JSON."""
    payload = result.model_dump()
    text = json.dumps(payload, default=str)
    if len(text) <= _TOOL_RESULT_MAX_CHARS:
        return text
    output = payload.get("output")
    if not isinstance(output, str):
        output = json.dumps(output, default=str)
    keep = {"output": 6000, "error": 1000, "diff": 1500}
    while True:
        text = json.dumps(
            {
                "success": result.success,
                "output": output[: keep["output"]] + " …[truncated]",
                "error": (result.error or "")[: keep["error"]] or None,
                "metadata": {"diff": (result.metadata.get("diff") or "")[: keep["diff"]]},
            }
        )
        # Escaping can inflate text several times over, so measure the result.
        if len(text) <= _TOOL_RESULT_MAX_CHARS or not any(keep.values()):
            return text
        keep = {name: size * 3 // 4 for name, size in keep.items()}


def _describe_llm_error(exc: Exception) -> tuple[str, dict[str, Any]]:
    """A message safe to store and show. The full error only goes to the log."""
    cause = exc.__cause__ or exc
    status = getattr(cause, "status_code", None) or getattr(
        getattr(cause, "response", None), "status_code", None
    )
    error = {"type": type(cause).__name__, "status": status}
    reason = f"HTTP {status}" if status else error["type"]
    return (
        f"The model request failed ({reason}). Retry, run `forge doctor`, "
        "or check the log for details."
    ), error


class ChatLoop:
    """
    Hermes-style think -> tool -> observe loop embedded in chat sessions.
    """

    def __init__(self):
        load_plugins()
        self.kernel = ExecutionKernel()
        self._queues: dict[str, list[asyncio.Queue]] = {}
        self._cancel_flags: set[str] = set()
        self._active: set[str] = set()

    def subscribe(self, session_id: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=_QUEUE_MAXSIZE)
        self._queues.setdefault(session_id, []).append(queue)
        return queue

    def unsubscribe(self, session_id: str, queue: asyncio.Queue) -> None:
        items = self._queues.get(session_id, [])
        if queue in items:
            items.remove(queue)
        if not items:
            self._queues.pop(session_id, None)

    def request_cancel(self, session_id: str) -> bool:
        """Ask the active loop for this session to stop after the current await."""
        self._cancel_flags.add(session_id)
        return True

    def _clear_cancel(self, session_id: str) -> None:
        self._cancel_flags.discard(session_id)

    def _raise_if_cancelled(self, session_id: str) -> None:
        if session_id in self._cancel_flags:
            raise ChatCancelled("Generation stopped by user.")

    async def _emit(self, session_id: str, event_type: str, payload: dict[str, Any]) -> None:
        body = {"session_id": session_id, **payload}
        await event_bus.publish(event_type, body)
        for queue in list(self._queues.get(session_id, [])):
            # A stalled subscriber loses its oldest events instead of growing forever.
            if queue.full():
                queue.get_nowait()
            queue.put_nowait({"type": event_type, "payload": body})

    def _tool_schemas(self) -> list[dict[str, Any]]:
        return [manifest.openai_tool() for manifest in registry.discover()]

    def _resolve_attachments(
        self,
        user_id: str,
        session_id: str,
        filenames: list[str] | None,
    ) -> list[dict[str, Any]]:
        resolved: list[dict[str, Any]] = []
        uploads = paths.uploads_path(user_id, session_id)
        for raw_name in filenames or []:
            name = Path(raw_name).name
            target = (uploads / name).resolve()
            if not target.is_relative_to(uploads.resolve()) or not target.is_file():
                continue
            mime, _ = mimetypes.guess_type(name)
            kind = "image" if target.suffix.lower() in _IMAGE_SUFFIXES else "file"
            resolved.append(
                {
                    "name": name,
                    "kind": kind,
                    "mime": mime or "application/octet-stream",
                    "bytes": target.stat().st_size,
                    "path": str(target),
                }
            )
        return resolved

    def _image_b64(self, path: str) -> str | None:
        file_path = Path(path)
        if not file_path.is_file() or file_path.suffix.lower() not in _IMAGE_SUFFIXES:
            return None
        stat = file_path.stat()
        return _encode_file(str(file_path), stat.st_mtime_ns, stat.st_size)

    def _history_as_messages(
        self,
        session_id: str,
        *,
        user_id: str,
    ) -> list[dict[str, Any]]:
        rows = storage.list_messages(session_id)
        # A compaction summary replaces everything before it.
        for index in range(len(rows) - 1, -1, -1):
            if (rows[index].get("metadata") or {}).get("compaction"):
                rows = rows[index:]
                break
        # Newest first, give out the image budget; older images are only named.
        budget = settings.IMAGE_HISTORY_LIMIT
        skip_images: set[str] = set()
        for row in reversed(rows):
            attachments = (row.get("metadata") or {}).get("attachments") or []
            count = sum(1 for item in attachments if item.get("kind") == "image")
            if count > budget and budget < settings.IMAGE_HISTORY_LIMIT:
                skip_images.add(row["message_id"])
                budget = 0
            else:
                budget -= count
        messages = [
            message
            for row in rows
            if (
                message := self._to_message(
                    row,
                    session_id=session_id,
                    user_id=user_id,
                    with_images=row["message_id"] not in skip_images,
                )
            )
        ]
        return self._answer_orphaned_tool_calls(messages)

    def _to_message(
        self,
        row: dict[str, Any],
        *,
        session_id: str,
        user_id: str,
        with_images: bool = True,
    ) -> dict[str, Any] | None:
        role = row["role"]
        if role not in {"user", "assistant", "system", "tool"}:
            return None
        item: dict[str, Any] = {"role": role, "content": row["content"]}
        meta = row.get("metadata") or {}
        if role == "tool" and meta.get("tool_call_id"):
            item["tool_call_id"] = meta["tool_call_id"]
            if meta.get("tool"):
                item["name"] = meta["tool"]
        if role == "assistant" and meta.get("tool_calls"):
            item["tool_calls"] = meta["tool_calls"]
        if role == "assistant" and meta.get("thinking"):
            item["thinking"] = meta["thinking"]
        if role == "user":
            images: list[Any] = []
            missing_names: list[str] = []
            for attachment in meta.get("attachments") or []:
                if attachment.get("missing") or attachment.get("deleted"):
                    missing_names.append(attachment.get("name") or "file")
                    continue
                if attachment.get("kind") != "image":
                    continue
                if not with_images:
                    item["content"] += f"\n[Earlier image not re-sent: {attachment.get('name')}]"
                    continue
                path = attachment.get("path") or ""
                encoded = self._image_b64(path)
                if not encoded:
                    # Fall back to uploads folder by name
                    encoded = self._image_b64(
                        str(paths.uploads_path(user_id, session_id) / attachment["name"])
                    )
                    path = str(paths.uploads_path(user_id, session_id) / attachment["name"])
                if encoded:
                    mime = attachment.get("mime") or mimetypes.guess_type(path)[0]
                    if not mime or not str(mime).startswith("image/"):
                        suffix = Path(path or attachment.get("name") or "").suffix.lower()
                        mime = {
                            ".png": "image/png",
                            ".jpg": "image/jpeg",
                            ".jpeg": "image/jpeg",
                            ".gif": "image/gif",
                            ".webp": "image/webp",
                            ".bmp": "image/bmp",
                        }.get(suffix, "image/png")
                    images.append({"data": encoded, "mime": mime})
                else:
                    missing_names.append(attachment.get("name") or "file")
            if images:
                item["images"] = images
            # Keep prior chat text as memory; note missing binaries so the model
            # does not invent that it can still see deleted files.
            if missing_names:
                note = (
                    "\n\n[Attachment unavailable — deleted from storage: "
                    + ", ".join(missing_names)
                    + "]"
                )
                item["content"] = f"{item.get('content') or ''}{note}"
        return item

    def _answer_orphaned_tool_calls(
        self,
        messages: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """
        Providers reject a history where a tool call has no result. Sessions can
        be left that way by a crash, so fill the gaps before sending.
        """
        answered = {m.get("tool_call_id") for m in messages if m["role"] == "tool"}
        repaired: list[dict[str, Any]] = []
        pending: list[dict[str, Any]] = []

        def flush() -> None:
            repaired.extend(pending)
            pending.clear()

        for message in messages:
            if message["role"] != "tool":
                flush()
            repaired.append(message)
            for call in message.get("tool_calls") or []:
                if call["id"] in answered:
                    continue
                pending.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "name": (call.get("function") or {}).get("name"),
                        "content": json.dumps(
                            {"success": False, "error": "Tool call was interrupted."}
                        ),
                    }
                )
        flush()
        return repaired

    def _store_tool_result(
        self,
        *,
        session_id: str,
        user_id: str,
        call: dict[str, Any],
        result: ToolResult,
    ) -> dict[str, Any]:
        return storage.add_message(
            session_id=session_id,
            user_id=user_id,
            role="tool",
            content=_serialize_result(result),
            metadata={
                "tool_call_id": call["id"],
                "tool": call["name"],
                "success": result.success,
            },
        )

    async def _run_tool_calls(
        self,
        calls: list[dict[str, Any]],
        *,
        user_id: str,
        session_id: str,
        project_root: str | None,
        role: str,
        step: int,
        history: list[dict[str, Any]],
    ) -> None:
        """Run each call and store exactly one result per call, whatever happens."""
        unanswered = list(calls)
        try:
            for call in calls:
                self._raise_if_cancelled(session_id)
                tool_name = call["name"]
                arguments = call.get("arguments") or {}
                await self._emit(
                    session_id,
                    "ToolStarted",
                    {
                        "tool": tool_name,
                        "arguments": arguments,
                        "call_id": call["id"],
                        "step": step,
                    },
                )
                try:
                    exec_kwargs = {
                        key: value
                        for key, value in arguments.items()
                        if not key.startswith("_") and key not in {"role", "tool_name"}
                    }
                    async with session_context_scope(
                        user_id=user_id,
                        session_id=session_id,
                        project_root=project_root,
                    ):
                        result = await self.kernel.execute(tool_name, role=role, **exec_kwargs)
                except Exception as exc:  # noqa: BLE001
                    # Unknown tool, permission denied, etc. The model should see it.
                    result = ToolResult(success=False, error=str(exc) or type(exc).__name__)

                row = self._store_tool_result(
                    session_id=session_id, user_id=user_id, call=call, result=result
                )
                unanswered.remove(call)
                history.append(self._to_message(row, session_id=session_id, user_id=user_id))
                await self._emit(
                    session_id,
                    "ToolFinished",
                    {
                        "tool": tool_name,
                        "success": result.success,
                        "output": result.output,
                        "error": result.error,
                        "diff": result.metadata.get("diff"),
                        "call_id": call["id"],
                        "step": step,
                    },
                )
        finally:
            for call in unanswered:
                self._store_tool_result(
                    session_id=session_id,
                    user_id=user_id,
                    call=call,
                    result=ToolResult(success=False, error="Tool call was interrupted."),
                )

    def is_busy(self, session_id: str) -> bool:
        return session_id in self._active

    async def compact(self, *, user_id: str, session_id: str) -> str | None:
        """
        Summarize the conversation so later turns send the summary instead.

        Messages stay in storage. Returns the summary, or None if there is too
        little to summarize.
        """
        if session_id in self._active:
            raise ChatBusy("A reply is already being generated for this chat.")
        self._active.add(session_id)
        try:
            history = self._history_as_messages(session_id, user_id=user_id)
            if len(history) < 4:
                return None
            transcript = "\n\n".join(
                f"{item['role']}: {(item.get('content') or '')[:2000]}" for item in history
            )[-_COMPACT_MAX_CHARS:]
            summary = (
                await llm_router.complete(
                    prompt=(
                        "Summarize this conversation so work can continue from the summary "
                        "alone. Keep the goal, decisions, files changed, current state and "
                        "what is still open.\n\n" + transcript
                    ),
                    system="You write concise, factual handover notes.",
                )
            ).strip()
            if not summary:
                raise RuntimeError("The model returned an empty summary.")
            storage.add_message(
                session_id=session_id,
                user_id=user_id,
                role="user",
                content=f"Summary of the conversation so far:\n{summary}",
                metadata={"compaction": True},
            )
            return summary
        finally:
            self._active.discard(session_id)

    def _usage_summary(self, usage: dict[str, int]) -> dict[str, Any]:
        return {**usage, "cost_usd": settings.estimate_cost(**usage)}

    def _assistant_metadata(
        self,
        response,
        *,
        extra: dict[str, Any] | None = None,
        model_info: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        meta: dict[str, Any] = dict(extra or {})
        if getattr(response, "thinking", None):
            meta["thinking"] = response.thinking
        if model_info:
            if model_info.get("model"):
                meta["model"] = model_info["model"]
            if model_info.get("provider"):
                meta["provider"] = model_info["provider"]
            if model_info.get("profile"):
                meta["profile"] = model_info["profile"]
        return meta

    async def run(self, *, session_id: str, **kwargs: Any) -> dict[str, Any]:
        """Run one turn. A session can only have one turn in flight."""
        if session_id in self._active:
            raise ChatBusy("A reply is already being generated for this chat.")
        self._active.add(session_id)
        self._clear_cancel(session_id)
        completed = False
        try:
            result = await self._run_turn(session_id=session_id, **kwargs)
            completed = True
            return result
        finally:
            self._active.discard(session_id)
            self._clear_cancel(session_id)
            if not completed:
                # Release stream subscribers waiting for the end of the turn.
                await self._emit(
                    session_id,
                    "ChatCompleted",
                    {"content": "", "steps": 0, "cancelled": False, "failed": True},
                )

    async def _run_turn(
        self,
        *,
        user_id: str,
        session_id: str,
        content: str,
        role: str | None = None,
        max_steps: int | None = None,
        attachments: list[str] | None = None,
    ) -> dict[str, Any]:
        session = storage.get_session(session_id)
        if not session or session["user_id"] != user_id:
            raise KeyError(f"Session '{session_id}' not found for user.")

        # Ensure workspace exists for tools
        paths.workspace_path(user_id, session_id)
        role = role or storage.get_user(user_id)["role"]

        from app.llm.profiles import resolve_llm_config

        resolved = resolve_llm_config()
        model_info = {
            "model": resolved.model,
            "provider": resolved.provider,
            "profile": resolved.profile_name,
        }

        text = (content or "").strip()
        resolved_attachments = self._resolve_attachments(user_id, session_id, attachments)
        if not text and not resolved_attachments:
            raise ValueError("Message content or attachments required.")

        needs_title = session["title"] in {"New chat", "New Chat"}

        user_meta: dict[str, Any] = {}
        if resolved_attachments:
            user_meta["attachments"] = [
                {
                    "name": item["name"],
                    "kind": item["kind"],
                    "mime": item["mime"],
                    "bytes": item["bytes"],
                    "path": item["path"],
                }
                for item in resolved_attachments
            ]

        storage.add_message(
            session_id=session_id,
            user_id=user_id,
            role="user",
            content=text or "(attachment)",
            metadata=user_meta or None,
        )
        await self._emit(
            session_id,
            "UserMessage",
            {"content": text or "(attachment)", "attachments": user_meta.get("attachments", [])},
        )

        max_steps = max_steps or settings.AGENT_MAX_STEPS
        tools = self._tool_schemas()
        system_prompt = build_system_prompt(session.get("project_root"))
        final_text = ""
        steps = 0
        cancelled = False
        usage = {"prompt_tokens": 0, "completion_tokens": 0}

        # Loaded once per turn; new messages are appended as they are stored.
        messages = self._history_as_messages(session_id, user_id=user_id)

        try:
            for step in range(1, max_steps + 1):
                self._raise_if_cancelled(session_id)
                steps = step
                await self._emit(session_id, "ModelThinking", {"step": step})
                failure: dict[str, Any] | None = None

                async def on_delta(delta: StreamDelta, *, _step: int = step) -> None:
                    self._raise_if_cancelled(session_id)
                    if delta.thinking:
                        await self._emit(
                            session_id,
                            "ThinkingDelta",
                            {"delta": delta.thinking, "step": _step},
                        )
                    if delta.content:
                        await self._emit(
                            session_id,
                            "ContentDelta",
                            {"delta": delta.content, "step": _step},
                        )

                try:
                    response = await llm_router.chat(
                        _trim_history(messages, settings.MAX_HISTORY_TOKENS),
                        tools=tools,
                        system=system_prompt,
                        on_delta=on_delta,
                    )
                except ChatCancelled:
                    raise
                except Exception as exc:  # noqa: BLE001
                    logger.warning("LLM chat failed: %s", exc)
                    message, failure = _describe_llm_error(exc)
                    response = LLMResponse(content=message)

                self._raise_if_cancelled(session_id)

                usage["prompt_tokens"] += response.prompt_tokens
                usage["completion_tokens"] += response.completion_tokens
                storage.record_tokens(
                    user_id=user_id,
                    session_id=session_id,
                    prompt_tokens=response.prompt_tokens,
                    completion_tokens=response.completion_tokens,
                )

                if response.thinking:
                    await self._emit(
                        session_id,
                        "AssistantThinking",
                        {"step": step, "thinking": response.thinking},
                    )

                if response.tool_calls:
                    openai_tool_calls = []
                    for call in response.tool_calls:
                        openai_tool_calls.append(
                            {
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": json.dumps(call.get("arguments") or {}),
                                },
                            }
                        )
                    row = storage.add_message(
                        session_id=session_id,
                        user_id=user_id,
                        role="assistant",
                        content=response.content or "",
                        metadata=self._assistant_metadata(
                            response,
                            extra={"tool_calls": openai_tool_calls},
                            model_info=model_info,
                        ),
                    )
                    messages.append(self._to_message(row, session_id=session_id, user_id=user_id))
                    await self._emit(
                        session_id,
                        "ToolCalls",
                        {
                            "step": step,
                            "tool_calls": response.tool_calls,
                            "thinking": response.thinking,
                        },
                    )

                    await self._run_tool_calls(
                        response.tool_calls,
                        user_id=user_id,
                        session_id=session_id,
                        project_root=session.get("project_root"),
                        role=role,
                        step=step,
                        history=messages,
                    )
                    continue

                final_text = (response.content or "").strip() or "Done."
                storage.add_message(
                    session_id=session_id,
                    user_id=user_id,
                    role="assistant",
                    content=final_text,
                    metadata=self._assistant_metadata(
                        response,
                        extra={
                            "usage": self._usage_summary(usage),
                            **({"stopped": "llm_error", "error": failure} if failure else {}),
                        },
                        model_info=model_info,
                    ),
                )
                await self._emit(
                    session_id,
                    "AssistantMessage",
                    {
                        "content": final_text,
                        "thinking": response.thinking,
                        "step": step,
                        "model": model_info.get("model"),
                        "provider": model_info.get("provider"),
                    },
                )
                break
            else:
                final_text = final_text or "Stopped after max tool steps."
                storage.add_message(
                    session_id=session_id,
                    user_id=user_id,
                    role="assistant",
                    content=final_text,
                    metadata={
                        "stopped": "max_steps",
                        "model": model_info.get("model"),
                        "provider": model_info.get("provider"),
                        "profile": model_info.get("profile"),
                    },
                )
        except ChatCancelled:
            cancelled = True
            final_text = (final_text or "").strip() or "Generation stopped."
            storage.add_message(
                session_id=session_id,
                user_id=user_id,
                role="assistant",
                content=final_text,
                metadata={
                    "stopped": "cancelled",
                    "model": model_info.get("model"),
                    "provider": model_info.get("provider"),
                    "profile": model_info.get("profile"),
                },
            )
            await self._emit(
                session_id,
                "ChatCancelled",
                {"content": final_text, "steps": steps},
            )

        if needs_title and final_text and not cancelled:
            await self._summarize_session_title(
                session_id=session_id,
                user_text=text or "(attachment)",
                assistant_text=final_text,
            )

        await self._emit(
            session_id,
            "ChatCompleted",
            {
                "content": final_text,
                "steps": steps,
                "cancelled": cancelled,
                "usage": self._usage_summary(usage),
            },
        )
        storage.audit(
            "chat.completed" if not cancelled else "chat.cancelled",
            {"session_id": session_id, "user_id": user_id, "steps": steps},
        )
        return {
            "session_id": session_id,
            "content": final_text,
            "steps": steps,
            "cancelled": cancelled,
            "usage": self._usage_summary(usage),
            "stats": storage.session_stats(session_id),
            "messages": storage.list_messages(session_id),
        }

    async def _summarize_session_title(
        self,
        *,
        session_id: str,
        user_text: str,
        assistant_text: str,
    ) -> None:
        """Set sidebar title after the first assistant reply (user + answer context)."""
        try:
            raw = await llm_router.complete(
                prompt=(
                    "Create a short chat sidebar title (3-7 words) for this conversation. "
                    "No quotes, no trailing punctuation, no markdown.\n\n"
                    f"User:\n{(user_text or '').strip()[:400]}\n\n"
                    f"Assistant:\n{(assistant_text or '').strip()[:400]}"
                ),
                system="You name chat sessions. Reply with only the title text.",
            )
            title = " ".join((raw or "").strip().split())[:60]
            if not title:
                title = " ".join((user_text or "Chat").split())[:48] or "Chat"
            storage.touch_session(session_id, title=title)
            await self._emit(session_id, "SessionTitle", {"title": title})
        except Exception as exc:  # noqa: BLE001
            logger.warning("Session title summary failed: %s", exc)
            fallback = " ".join((user_text or "Chat").split())[:48] or "Chat"
            storage.touch_session(session_id, title=fallback)
            await self._emit(session_id, "SessionTitle", {"title": fallback})


chat_loop = ChatLoop()
