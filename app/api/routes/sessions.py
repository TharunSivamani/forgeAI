from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.agents.chat_loop import chat_loop
from app.agents.errors import ChatBusy
from app.api.deps import get_owned_session, resolve_user_id
from app.observability.metrics import metrics
from app.storage.db import storage
from app.storage.paths import paths

router = APIRouter()


class SessionCreate(BaseModel):
    title: str = "New chat"
    user_id: str | None = None
    project_root: str | None = None


class ChatRequest(BaseModel):
    content: str = ""
    user_id: str | None = None
    attachments: list[str] = Field(default_factory=list)


@router.post("/sessions")
def create_session(
    request: SessionCreate | None = None,
    user_id: str = Depends(resolve_user_id),
):
    uid = (request.user_id if request else None) or user_id
    if not storage.get_user(uid):
        raise HTTPException(status_code=404, detail="User not found")
    title = request.title if request else "New chat"
    project_root = request.project_root if request else None
    try:
        return storage.create_session(uid, title=title, project_root=project_root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/sessions")
def list_sessions(user_id: str = Depends(resolve_user_id)):
    return {"sessions": storage.list_sessions(user_id)}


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
    return meta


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


@router.post("/sessions/{session_id}/chat")
async def session_chat(
    session_id: str,
    request: ChatRequest,
    user_id: str = Depends(resolve_user_id),
):
    uid = request.user_id or user_id
    session = storage.get_session(session_id)
    if not session or session["user_id"] != uid:
        raise HTTPException(status_code=404, detail="Session not found")
    if not (request.content or "").strip() and not request.attachments:
        raise HTTPException(status_code=400, detail="content or attachments required")
    user = storage.get_user(uid)
    metrics.incr("chat.requests")
    try:
        result = await chat_loop.run(
            user_id=uid,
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
