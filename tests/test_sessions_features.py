"""Compaction, retry and resumable sessions."""

import pytest
from fastapi.testclient import TestClient

from app.agents import chat_loop as module
from app.agents.errors import ChatBusy
from app.main import app
from app.storage.db import storage


def _session() -> tuple[str, str]:
    user = storage.create_user(name="t", role="owner")["user_id"]
    return user, storage.create_session(user)["session_id"]


def _say(user_id: str, session_id: str, role: str, content: str, **metadata):
    storage.add_message(
        session_id=session_id,
        user_id=user_id,
        role=role,
        content=content,
        metadata=metadata or None,
    )


async def test_compaction_replaces_older_history_but_keeps_it_stored(monkeypatch):
    async def complete(*_, **__):
        return "we built a thing"

    monkeypatch.setattr(module.llm_router, "complete", complete)
    user_id, session_id = _session()
    for index in range(2):
        _say(user_id, session_id, "user", f"q{index}")
        _say(user_id, session_id, "assistant", f"a{index}")

    await module.chat_loop.compact(user_id=user_id, session_id=session_id)
    _say(user_id, session_id, "user", "next")

    history = module.chat_loop._history_as_messages(session_id, user_id=user_id)
    assert [m["content"] for m in history] == [
        "Summary of the conversation so far:\nwe built a thing",
        "next",
    ]
    assert len(storage.list_messages(session_id)) == 6


async def test_compaction_refuses_while_generating():
    module.chat_loop._active.add("busy2")
    try:
        with pytest.raises(ChatBusy):
            await module.chat_loop.compact(user_id="local", session_id="busy2")
    finally:
        module.chat_loop._active.discard("busy2")


def test_delete_last_turn_removes_only_that_turn():
    user_id, session_id = _session()
    _say(user_id, session_id, "user", "first")
    _say(user_id, session_id, "assistant", "one")
    _say(user_id, session_id, "user", "second")
    _say(user_id, session_id, "assistant", "two")

    assert storage.delete_last_turn(session_id)["content"] == "second"
    assert [m["content"] for m in storage.list_messages(session_id)] == ["first", "one"]


def test_empty_sessions_are_not_resumable():
    user_id, session_id = _session()
    assert storage.recent_sessions_with_messages(user_id) == []
    _say(user_id, session_id, "user", "hi")
    [found] = storage.recent_sessions_with_messages(user_id)
    assert found["session_id"] == session_id


def test_retry_endpoint():
    client = TestClient(app)
    session_id = client.post("/sessions").json()["session_id"]
    url = f"/sessions/{session_id}/messages/last-turn"
    assert client.delete(url).status_code == 404
    _say("local", session_id, "user", "again please")
    assert client.delete(url).json() == {"content": "again please", "attachments": []}
