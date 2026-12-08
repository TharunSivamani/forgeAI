"""Pending tool approvals: a tool call waits here until the user answers.

The chat loop asks `request()` and waits. Whatever shows the question (the CLI prompt or
the web UI) answers through `resolve()`. Everything is in memory, like the chat streams.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Decision:
    allow: bool
    # "once" runs this call; "chat" also allows this tool for the rest of the chat.
    scope: str = "once"
    # What the user told the model, shown to it when the call is declined.
    feedback: str | None = None
    # Why there was no answer from the user.
    timed_out: bool = False
    cancelled: bool = False


@dataclass
class PendingApproval:
    session_id: str
    call_id: str
    tool: str
    arguments: dict[str, Any]
    reason: str
    preview: str | None
    created_at: float = field(default_factory=time.time)
    future: asyncio.Future[Decision] | None = None
    # Set the moment someone answers, so a second answer is refused straight away.
    answered: bool = False

    def public(self) -> dict[str, Any]:
        return {
            "call_id": self.call_id,
            "tool": self.tool,
            "arguments": self.arguments,
            "reason": self.reason,
            "preview": self.preview,
            "created_at": self.created_at,
        }


class ApprovalBroker:
    def __init__(self) -> None:
        self._pending: dict[tuple[str, str], PendingApproval] = {}
        self._grants: dict[str, set[str]] = {}

    @staticmethod
    def _deliver(pending: PendingApproval, decision: Decision) -> bool:
        """Hand over an answer. Safe from any thread: routes run in a thread pool."""
        if pending.answered or pending.future is None:
            return False
        pending.answered = True
        future = pending.future

        def finish() -> None:
            if not future.done():
                future.set_result(decision)

        future.get_loop().call_soon_threadsafe(finish)
        return True

    async def request(
        self,
        *,
        session_id: str,
        call_id: str,
        tool: str,
        arguments: dict[str, Any],
        reason: str,
        preview: str | None,
        timeout: float,
    ) -> Decision:
        """Wait for the user's answer. No answer in `timeout` seconds counts as no."""
        key = (session_id, call_id)
        pending = PendingApproval(
            session_id, call_id, tool, arguments, reason, preview, future=asyncio.Future()
        )
        self._pending[key] = pending
        try:
            return await asyncio.wait_for(pending.future, timeout=timeout)
        except TimeoutError:
            return Decision(allow=False, timed_out=True)
        finally:
            self._pending.pop(key, None)

    def resolve(
        self,
        session_id: str,
        call_id: str,
        *,
        allow: bool,
        scope: str = "once",
        feedback: str | None = None,
    ) -> bool:
        """Answer a waiting call. False when nothing is waiting (already answered or gone)."""
        pending = self._pending.get((session_id, call_id))
        if pending is None:
            return False
        return self._deliver(
            pending,
            Decision(
                allow=allow,
                scope=scope if allow else "once",
                feedback=(feedback or "").strip() or None,
            ),
        )

    def pending(self, session_id: str) -> list[dict[str, Any]]:
        """Questions still waiting in this chat, oldest first."""
        items = [p for (sid, _), p in self._pending.items() if sid == session_id]
        return [p.public() for p in sorted(items, key=lambda p: p.created_at)]

    def cancel_session(self, session_id: str) -> None:
        """The chat was stopped: release everything it was waiting on."""
        for (sid, _), pending in list(self._pending.items()):
            if sid == session_id:
                self._deliver(pending, Decision(allow=False, cancelled=True))

    def grant(self, session_id: str, tool: str) -> None:
        self._grants.setdefault(session_id, set()).add(tool)

    def has_grant(self, session_id: str, tool: str) -> bool:
        return tool in self._grants.get(session_id, set())

    def forget(self, session_id: str) -> None:
        self._grants.pop(session_id, None)


approval_broker = ApprovalBroker()
