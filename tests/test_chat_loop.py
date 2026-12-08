"""Chat history must stay valid whatever a tool call does."""

import asyncio
import json

import pytest

from app.agents import chat_loop as module
from app.agents.errors import ChatBusy
from app.llm.base import LLMResponse
from app.storage.db import storage


def _call(name: str, call_id: str = "c1", **arguments) -> dict:
    return {"id": call_id, "name": name, "arguments": arguments}


def _fake_llm(monkeypatch, *responses):
    queue = list(responses)

    async def chat(messages, **_):
        item = queue.pop(0) if queue else LLMResponse(content="done")
        if isinstance(item, Exception):
            raise item
        return item

    async def complete(*_, **__):
        return "title"

    monkeypatch.setattr(module.llm_router, "chat", chat)
    monkeypatch.setattr(module.llm_router, "complete", complete)


def _session(role: str = "owner") -> tuple[str, str]:
    user = storage.create_user(name="t", role=role)
    return user["user_id"], storage.create_session(user["user_id"])["session_id"]


def _tool_rows(session_id: str) -> list[dict]:
    return [row for row in storage.list_messages(session_id) if row["role"] == "tool"]


@pytest.mark.parametrize(
    ("role", "tool"),
    [("owner", "no_such_tool"), ("viewer", "terminal")],
)
async def test_failed_tool_call_still_gets_a_result(monkeypatch, role, tool):
    _fake_llm(monkeypatch, LLMResponse(content=None, tool_calls=[_call(tool, command="ls")]))
    user_id, session_id = _session(role)

    result = await module.chat_loop.run(user_id=user_id, session_id=session_id, content="go")

    assert result["content"] == "done"
    [row] = _tool_rows(session_id)
    assert row["metadata"]["tool_call_id"] == "c1"
    assert row["metadata"]["success"] is False


async def test_cancel_answers_every_pending_call(monkeypatch):
    calls = [_call("calculator", "a", expression="1"), _call("calculator", "b", expression="2")]
    _fake_llm(monkeypatch, LLMResponse(content=None, tool_calls=calls))
    user_id, session_id = _session()
    original = module.chat_loop.kernel.execute

    async def execute(*args, **kwargs):
        module.chat_loop.request_cancel(session_id)
        return await original(*args, **kwargs)

    monkeypatch.setattr(module.chat_loop.kernel, "execute", execute)

    result = await module.chat_loop.run(user_id=user_id, session_id=session_id, content="go")

    assert result["cancelled"] is True
    assert [r["metadata"]["tool_call_id"] for r in _tool_rows(session_id)] == ["a", "b"]


async def test_llm_failure_reports_error_and_runs_no_tool(monkeypatch):
    _fake_llm(monkeypatch, RuntimeError("boom"))
    user_id, session_id = _session()

    result = await module.chat_loop.run(
        user_id=user_id, session_id=session_id, content="run rm -rf ."
    )

    # The raw error (URLs, response bodies) must not reach history or the UI.
    assert "boom" not in result["content"]
    assert "RuntimeError" in result["content"]
    assert result["messages"][-1]["metadata"]["error"]["type"] == "RuntimeError"
    assert _tool_rows(session_id) == []


async def test_second_turn_on_same_session_is_rejected():
    module.chat_loop._active.add("busy")
    try:
        with pytest.raises(ChatBusy):
            await module.chat_loop.run(user_id="local", session_id="busy", content="x")
    finally:
        module.chat_loop._active.discard("busy")


def test_orphaned_tool_calls_are_repaired():
    history = [
        {"role": "assistant", "content": "", "tool_calls": [{"id": "x", "function": {}}]},
        {"role": "user", "content": "hello"},
    ]
    repaired = module.chat_loop._answer_orphaned_tool_calls(history)
    assert [m["role"] for m in repaired] == ["assistant", "tool", "user"]


async def test_concurrent_sessions_keep_their_own_role(monkeypatch):
    """A viewer must not borrow the owner's permissions from a turn running alongside."""

    async def chat(messages, **_):
        await asyncio.sleep(0)
        if messages[-1]["role"] == "tool":
            return LLMResponse(content="done")
        return LLMResponse(content=None, tool_calls=[_call("calculator", expression="1+1")])

    async def complete(*_, **__):
        return "title"

    monkeypatch.setattr(module.llm_router, "chat", chat)
    monkeypatch.setattr(module.llm_router, "complete", complete)
    owner, viewer = _session("owner"), _session("viewer")

    await asyncio.gather(
        *(
            module.chat_loop.run(user_id=user_id, session_id=session_id, content="go")
            for user_id, session_id in (owner, viewer)
        )
    )

    assert _tool_rows(owner[1])[0]["metadata"]["success"] is True
    assert _tool_rows(viewer[1])[0]["metadata"]["success"] is False


async def test_stream_gets_completion_when_a_turn_crashes(monkeypatch):
    user_id, session_id = _session()
    queue = module.chat_loop.subscribe(session_id)

    def explode(**_):
        raise OSError("disk full")

    monkeypatch.setattr(module.storage, "record_tokens", explode)
    _fake_llm(monkeypatch)

    with pytest.raises(OSError):
        await module.chat_loop.run(user_id=user_id, session_id=session_id, content="go")

    events = [queue.get_nowait()["type"] for _ in range(queue.qsize())]
    module.chat_loop.unsubscribe(session_id, queue)
    assert events[-1] == "ChatCompleted"


def _turn(label: str) -> list[dict]:
    return [
        {"role": "user", "content": label * 400},
        {"role": "assistant", "content": "", "tool_calls": [{"id": label}]},
        {"role": "tool", "tool_call_id": label, "content": label * 400},
    ]


def test_trim_drops_whole_turns_and_keeps_the_latest():
    history = _turn("a") + _turn("b") + _turn("c")
    assert module._trim_history(history, 10_000) == history
    assert module._trim_history(history, 500) == _turn("b") + _turn("c")
    assert module._trim_history(history, 1) == _turn("c")


def test_long_tool_output_stays_valid_json():
    result = module.ToolResult(success=True, output='"\\' * 20_000)
    assert json.loads(module._serialize_result(result))["output"].endswith("[truncated]")
