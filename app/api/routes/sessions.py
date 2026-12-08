from __future__ import annotations

import asyncio
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.agents.chat_loop import chat_loop, clean_title
from app.agents.errors import ChatBusy
from app.api.deps import default_project_root, get_owned_session, resolve_user_id
from app.llm.catalog import model_catalog
from app.llm.profiles import resolve_llm_config
from app.observability.metrics import metrics
from app.runtime.approvals import approval_broker
from app.storage.db import storage
from app.storage.paths import paths

router = APIRouter()


class SessionCreate(BaseModel):
    title: str = "New chat"
    project_root: str | None = None


class SessionUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    # "" or null clears the override.
    model: str | None = Field(default=None, max_length=200)


class ApprovalDecision(BaseModel):
    allow: bool
    # "chat" also allows this tool for the rest of the chat.
    scope: Literal["once", "chat"] = "once"
    # Shown to the model when the call is declined.
    feedback: str | None = Field(default=None, max_length=500)


class ChatRequest(BaseModel):
    content: str = ""
    attachments: list[str] = Field(default_factory=list)


@router.post("/sessions")
def create_session(
    http_request: Request,
    request: SessionCreate | None = None,
    user_id: str = Depends(resolve_user_id),
):
    if not storage.get_user(user_id):
        raise HTTPException(status_code=404, detail="User not found")
    title = request.title if request else "New chat"
    project_root = (request.project_root if request else None) or default_project_root(http_request)
    try:
        return storage.create_session(user_id, title=title, project_root=project_root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/sessions")
def list_sessions(user_id: str = Depends(resolve_user_id)):
    return {"sessions": storage.list_sessions(user_id)}


@router.get("/sessions/search")
def search_sessions(q: str, user_id: str = Depends(resolve_user_id)):
    """Ids of chats whose title or messages contain the text."""
    return {"session_ids": storage.search_sessions(user_id, q)}


@router.delete("/sessions")
async def delete_all_sessions(
    keep_artifacts: bool = True,
    user_id: str = Depends(resolve_user_id),
):
    """
    Delete every chat/session for the current user.
    By default artifacts are retained under the user's retained_artifacts store.
    """
    if any(chat_loop.is_busy(item["session_id"]) for item in storage.list_sessions(user_id)):
        raise HTTPException(status_code=409, detail="Stop the running reply before clearing chats.")
    result = storage.delete_all_sessions(user_id, keep_artifacts=keep_artifacts)
    return result


@router.delete("/sessions/{session_id}", dependencies=[Depends(get_owned_session)])
async def delete_session(
    session_id: str,
    keep_artifacts: bool = True,
    user_id: str = Depends(resolve_user_id),
):
    if chat_loop.is_busy(session_id):
        raise HTTPException(status_code=409, detail="Stop the running reply before deleting.")
    if not storage.delete_session(session_id, user_id, keep_artifacts=keep_artifacts):
        raise HTTPException(status_code=404, detail="Session not found")
    return {
        "deleted": True,
        "session_id": session_id,
        "keep_artifacts": keep_artifacts,
    }


@router.get("/sessions/{session_id}")
def get_session(
    session_id: str,
    user_id: str = Depends(resolve_user_id),
    session: dict = Depends(get_owned_session),
):
    meta = paths.read_json(paths.meta_path(user_id, session_id), session)
    meta["project_root"] = session.get("project_root") or meta.get("project_root")
    meta["model_override"] = session.get("model_override")
    return meta


@router.patch("/sessions/{session_id}")
async def update_session(
    session_id: str,
    body: SessionUpdate,
    user_id: str = Depends(resolve_user_id),
    session: dict = Depends(get_owned_session),
):
    """Rename a chat and/or pin it to a model. `model: ""` goes back to the profile's."""
    fields = body.model_fields_set
    if "model" in fields and body.model:
        resolved = resolve_llm_config()
        known = model_catalog.peek(resolved.provider, resolved.base_url, resolved.api_key)
        # Only checked when a list is cached; an unreachable provider must not block a rename.
        wanted = body.model.strip().removeprefix("azure/")
        if known and wanted not in known:
            raise HTTPException(status_code=400, detail=f"Unknown model: {body.model}")
    if "title" in fields:
        title = clean_title(body.title, "")
        if not title:
            raise HTTPException(status_code=400, detail="Title must not be empty")
        storage.touch_session(session_id, title=title)
    if "model" in fields:
        storage.set_session_model(session_id, user_id, body.model)
    updated = storage.get_session(session_id) or session
    return {
        "session_id": session_id,
        "title": updated["title"],
        "model_override": updated.get("model_override"),
    }


@router.get("/sessions/{session_id}/messages", dependencies=[Depends(get_owned_session)])
def get_messages(session_id: str):
    return {"messages": storage.list_messages(session_id)}


@router.delete(
    "/sessions/{session_id}/messages/last-turn", dependencies=[Depends(get_owned_session)]
)
async def delete_last_turn(session_id: str):
    """Drop the last exchange so it can be sent again. File changes are kept."""
    if chat_loop.is_busy(session_id):
        raise HTTPException(status_code=409, detail="A reply is still being generated.")
    removed = storage.delete_last_turn(session_id)
    if removed is None:
        raise HTTPException(status_code=404, detail="Nothing to retry")
    return removed


@router.post("/sessions/{session_id}/chat", dependencies=[Depends(get_owned_session)])
async def session_chat(
    session_id: str,
    request: ChatRequest,
    user_id: str = Depends(resolve_user_id),
):
    if not (request.content or "").strip() and not request.attachments:
        raise HTTPException(status_code=400, detail="content or attachments required")
    user = storage.get_user(user_id)
    metrics.incr("chat.requests")
    try:
        result = await chat_loop.run(
            user_id=user_id,
            session_id=session_id,
            content=request.content,
            role=user["role"] if user else "owner",
            attachments=request.attachments,
        )
    except ChatBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result


@router.get("/sessions/{session_id}/approvals", dependencies=[Depends(get_owned_session)])
def pending_approvals(session_id: str):
    """Questions the agent is waiting on, so a reloaded page can show them again."""
    return {"approvals": approval_broker.pending(session_id)}


@router.post(
    "/sessions/{session_id}/approvals/{call_id}", dependencies=[Depends(get_owned_session)]
)
def decide_approval(session_id: str, call_id: str, body: ApprovalDecision):
    resolved = approval_broker.resolve(
        session_id,
        call_id,
        allow=body.allow,
        scope=body.scope,
        feedback=body.feedback,
    )
    if not resolved:
        raise HTTPException(status_code=404, detail="Nothing is waiting for that approval.")
    return {"resolved": True, "call_id": call_id}


@router.post("/sessions/{session_id}/chat/cancel", dependencies=[Depends(get_owned_session)])
async def cancel_session_chat(session_id: str):
    chat_loop.request_cancel(session_id)
    return {"cancelled": True, "session_id": session_id}


@router.get("/sessions/{session_id}/stream", dependencies=[Depends(get_owned_session)])
async def session_stream(session_id: str):

    queue = chat_loop.subscribe(session_id)

    async def event_generator():
        try:
            yield f"data: {json.dumps({'type': 'subscribed', 'payload': {'session_id': session_id}})}\n\n"
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=20.0)
                except TimeoutError:
                    yield f"data: {json.dumps({'type': 'heartbeat'})}\n\n"
                    continue
                yield f"data: {json.dumps(event, default=str)}\n\n"
                if event.get("type") == "ChatCompleted":
                    break
        finally:
            chat_loop.unsubscribe(session_id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/sessions/{session_id}/stats", dependencies=[Depends(get_owned_session)])
def session_stats(session_id: str):
    return storage.session_stats(session_id)
