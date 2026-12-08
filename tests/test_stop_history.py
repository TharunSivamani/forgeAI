"""A stopped turn ends there: the model is not shown what the stop left behind."""

import asyncio
import json

import pytest

from app.agents import chat_loop as chat_module
from app.agents.chat_loop import chat_loop
from app.core.config import settings
from app.llm.base import LLMResponse
from app.runtime.approvals import approval_broker
from app.storage.db import storage


@pytest.fixture
def chat(tmp_path):
    user = storage.create_user(name="t", role="owner")
    sid = storage.create_session(user["user_id"], project_root=str(tmp_path))["session_id"]
    return user["user_id"], sid


def _add(sid, user_id, role, content="", **metadata):
    storage.add_message(
        session_id=sid, user_id=user_id, role=role, content=content, metadata=metadata
    )


def _call(call_id, name="write_file"):
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": "{}"}}


def _result(ok, error=None, output=None):
    return json.dumps({"success": ok, "output": output, "error": error})


def _history(user_id, sid):
    return chat_loop._history_as_messages(sid, user_id=user_id)


def test_a_turn_stopped_before_anything_happened_is_not_shown_to_the_model(chat):
    user_id, sid = chat
    _add(sid, user_id, "user", "create hello.txt")
    _add(sid, user_id, "assistant", "", tool_calls=[_call("c1")])
    _add(
        sid,
        user_id,
        "tool",
        _result(False, "Stopped"),
        tool_call_id="c1",
        tool="write_file",
        cancelled=True,
    )
    _add(sid, user_id, "assistant", "Generation stopped.", stopped="cancelled", placeholder=True)
    _add(sid, user_id, "user", "try again")
    # The stopped request is gone too, so "try again" is not read as "do that again".
    assert [(m["role"], m["content"]) for m in _history(user_id, sid)] == [("user", "try again")]


def test_everything_stays_in_the_transcript_for_the_user(chat):
    user_id, sid = chat
    _add(sid, user_id, "user", "go")
    _add(sid, user_id, "assistant", "", tool_calls=[_call("c1")])
    _add(sid, user_id, "tool", _result(False), tool_call_id="c1", tool="write_file", cancelled=True)
    _add(sid, user_id, "assistant", "Generation stopped.", stopped="cancelled", placeholder=True)
    assert [m["role"] for m in storage.list_messages(sid)] == [
        "user",
        "assistant",
        "tool",
        "assistant",
    ]


def test_text_the_model_wrote_before_the_stop_is_kept(chat):
    user_id, sid = chat
    _add(sid, user_id, "user", "go")
    _add(sid, user_id, "assistant", "Let me write that file.", tool_calls=[_call("c1")])
    _add(sid, user_id, "tool", _result(False), tool_call_id="c1", tool="write_file", cancelled=True)
    _add(sid, user_id, "assistant", "Let me write that file.", stopped="cancelled")
    history = _history(user_id, sid)
    assert [m["content"] for m in history] == [
        "go",
        "Let me write that file.",
        "Let me write that file.",
    ]
    assert all("tool_calls" not in m for m in history)


def test_a_stopped_turn_that_got_somewhere_keeps_that_work_and_its_request(chat):
    user_id, sid = chat
    _add(sid, user_id, "user", "read it then write it")
    _add(sid, user_id, "assistant", "", tool_calls=[_call("r1", "read_file")])
    _add(
        sid, user_id, "tool", _result(True, output="file text"), tool_call_id="r1", tool="read_file"
    )
    _add(sid, user_id, "assistant", "", tool_calls=[_call("w1")])
    _add(sid, user_id, "tool", _result(False), tool_call_id="w1", tool="write_file", cancelled=True)
    _add(sid, user_id, "assistant", "Generation stopped.", stopped="cancelled", placeholder=True)
    history = _history(user_id, sid)
    assert [m["role"] for m in history] == ["user", "assistant", "tool"]
    assert history[2]["tool_call_id"] == "r1"


def test_finished_calls_from_the_same_turn_are_kept(chat):
    user_id, sid = chat
    _add(sid, user_id, "user", "go")
    _add(sid, user_id, "assistant", "", tool_calls=[_call("done", "read_file"), _call("c2")])
    _add(sid, user_id, "tool", _result(True, output="text"), tool_call_id="done", tool="read_file")
    _add(sid, user_id, "tool", _result(False), tool_call_id="c2", tool="write_file", cancelled=True)
    history = _history(user_id, sid)
    assert [m["role"] for m in history] == ["user", "assistant", "tool"]
    assert [c["id"] for c in history[1]["tool_calls"]] == ["done"]
    assert history[2]["tool_call_id"] == "done"


def test_chats_stopped_before_this_change_are_cleaned_up_too(chat):
    user_id, sid = chat
    _add(sid, user_id, "user", "create hello.txt")
    _add(sid, user_id, "assistant", "", tool_calls=[_call("c1")])
    _add(
        sid,
        user_id,
        "tool",
        _result(False, "The chat was stopped before this was approved. Nothing was changed."),
        tool_call_id="c1",
        tool="write_file",
    )
    _add(sid, user_id, "assistant", "Generation stopped.", stopped="cancelled")
    _add(sid, user_id, "user", "hello")
    assert [m["content"] for m in _history(user_id, sid)] == ["hello"]


def test_a_failed_call_that_was_not_a_stop_still_reaches_the_model(chat):
    user_id, sid = chat
    _add(sid, user_id, "user", "go")
    _add(sid, user_id, "assistant", "", tool_calls=[_call("c1")])
    _add(
        sid, user_id, "tool", _result(False, "File not found"), tool_call_id="c1", tool="read_file"
    )
    assert [m["role"] for m in _history(user_id, sid)] == ["user", "assistant", "tool"]


async def test_after_stopping_an_approval_the_next_message_starts_clean(monkeypatch, chat):
    monkeypatch.setattr(settings, "APPROVAL_MODE", "ask")
    user_id, sid = chat
    sent = []

    async def llm_chat(messages, **_):
        sent.append(json.dumps(messages))
        if len(sent) == 1:
            call = {
                "id": "w1",
                "name": "write_file",
                "arguments": {"path": "a.txt", "content": "x"},
            }
            return LLMResponse(content=None, tool_calls=[call])
        return LLMResponse(content="Done.")

    async def complete(*_, **__):
        return "title"

    monkeypatch.setattr(chat_module.llm_router, "chat", llm_chat)
    monkeypatch.setattr(chat_module.llm_router, "complete", complete)

    queue = chat_loop.subscribe(sid)
    task = asyncio.create_task(
        chat_loop.run(user_id=user_id, session_id=sid, content="create a.txt", role="owner")
    )
    while (await asyncio.wait_for(queue.get(), 5))["type"] != "ToolApprovalRequested":
        pass
    chat_loop.request_cancel(sid)
    stopped = await asyncio.wait_for(task, 10)
    chat_loop.unsubscribe(sid, queue)
    assert stopped["cancelled"] is True

    result = await chat_loop.run(user_id=user_id, session_id=sid, content="hello", role="owner")

    assert result["content"] == "Done."
    second_request = sent[1]
    for leftover in ("stopped", "interrupted", "w1", "write_file", "create a.txt"):
        assert leftover not in second_request
    assert "hello" in second_request
    approval_broker.forget(sid)


def test_a_declined_request_does_not_veto_asking_again_later(chat):
    user_id, sid = chat
    _add(sid, user_id, "user", "create hello.txt")
    _add(sid, user_id, "assistant", "", tool_calls=[_call("c1")])
    _add(
        sid,
        user_id,
        "tool",
        _result(False, "The user declined this."),
        tool_call_id="c1",
        tool="write_file",
        declined=True,
    )
    _add(sid, user_id, "assistant", "It was declined, so nothing changed.")
    _add(sid, user_id, "user", "create hello.txt")
    # The old refusal is closed; the repeated request stands on its own.
    assert [(m["role"], m["content"]) for m in _history(user_id, sid)] == [
        ("user", "create hello.txt")
    ]


def test_the_model_still_sees_a_refusal_it_has_to_answer(chat):
    user_id, sid = chat
    _add(sid, user_id, "user", "create hello.txt")
    _add(sid, user_id, "assistant", "", tool_calls=[_call("c1")])
    _add(
        sid,
        user_id,
        "tool",
        _result(False, "The user declined this."),
        tool_call_id="c1",
        tool="write_file",
        declined=True,
    )
    roles = [m["role"] for m in _history(user_id, sid)]
    assert roles == ["user", "assistant", "tool"]


def test_chats_declined_before_the_flag_existed_are_closed_too(chat):
    user_id, sid = chat
    _add(sid, user_id, "user", "create hello.txt")
    _add(sid, user_id, "assistant", "", tool_calls=[_call("c1")])
    _add(
        sid,
        user_id,
        "tool",
        _result(False, "The user declined this. Do not repeat this call; ask what they want."),
        tool_call_id="c1",
        tool="write_file",
    )
    _add(sid, user_id, "assistant", "Declined.")
    _add(sid, user_id, "user", "ok, create it again")
    assert [m["content"] for m in _history(user_id, sid)] == ["ok, create it again"]
