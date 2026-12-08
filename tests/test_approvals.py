"""Tools that change files ask first; the answer decides whether they run."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.agents import chat_loop as chat_module
from app.agents.chat_loop import chat_loop
from app.core.config import settings
from app.llm.base import LLMResponse
from app.main import app
from app.runtime.approvals import ApprovalBroker, approval_broker
from app.storage.db import storage
from app.tools.context import session_context_scope
from app.tools.filesystem.tool import FilesystemTool
from app.tools.patch.tool import PatchTool
from app.tools.write_file.tool import WriteFileTool

client = TestClient(app)


# ---- the broker -----------------------------------------------------------------


async def _ask(broker, timeout=5.0, call_id="c1"):
    return await broker.request(
        session_id="s",
        call_id=call_id,
        tool="write_file",
        arguments={"path": "a.txt"},
        reason="Create a.txt",
        preview="+x",
        timeout=timeout,
    )


async def test_an_answer_releases_the_waiting_call():
    broker = ApprovalBroker()
    waiting = asyncio.create_task(_ask(broker))
    await asyncio.sleep(0)
    [item] = broker.pending("s")
    assert (item["call_id"], item["reason"], item["preview"]) == ("c1", "Create a.txt", "+x")
    assert broker.resolve("s", "c1", allow=True, scope="chat")
    decision = await waiting
    assert decision.allow and decision.scope == "chat"
    assert broker.pending("s") == []


async def test_no_answer_in_time_counts_as_no():
    decision = await _ask(ApprovalBroker(), timeout=0.05)
    assert not decision.allow and decision.timed_out


async def test_stopping_the_chat_releases_the_call():
    broker = ApprovalBroker()
    waiting = asyncio.create_task(_ask(broker))
    await asyncio.sleep(0)
    broker.cancel_session("s")
    decision = await waiting
    assert not decision.allow and decision.cancelled


async def test_an_answer_can_only_be_given_once_and_only_while_waiting():
    broker = ApprovalBroker()
    assert broker.resolve("s", "missing", allow=True) is False
    waiting = asyncio.create_task(_ask(broker))
    await asyncio.sleep(0)
    assert broker.resolve("s", "c1", allow=False, feedback="  use a different name ")
    assert broker.resolve("s", "c1", allow=True) is False
    decision = await waiting
    assert not decision.allow and decision.feedback == "use a different name"


async def test_an_answer_from_another_thread_wakes_the_chat():
    broker = ApprovalBroker()
    waiting = asyncio.create_task(_ask(broker))
    await asyncio.sleep(0)
    answered = await asyncio.to_thread(broker.resolve, "s", "c1", allow=True)
    assert answered is True
    assert (await asyncio.wait_for(waiting, timeout=1)).allow


def test_a_grant_covers_one_tool_in_one_chat():
    broker = ApprovalBroker()
    broker.grant("s", "write_file")
    assert broker.has_grant("s", "write_file")
    assert not broker.has_grant("s", "patch")
    assert not broker.has_grant("other", "write_file")
    broker.forget("s")
    assert not broker.has_grant("s", "write_file")


# ---- what each write tool shows ---------------------------------------------------


@pytest.fixture
def project(sample_project):
    with session_context_scope("local", "", str(sample_project)):
        yield sample_project


def test_creating_a_file_shows_its_content_as_a_diff(project):
    request = WriteFileTool().needs_approval(path="notes.txt", content="hello\n")
    assert request.reason == "Create notes.txt"
    assert "+hello" in request.preview


def test_overwriting_shows_what_changes(project):
    request = WriteFileTool().needs_approval(path="main.py", content="print('bye')\n")
    assert request.reason == "Overwrite main.py"
    assert "-print('hello')" in request.preview and "+print('bye')" in request.preview


def test_writing_identical_content_asks_nothing(project):
    assert WriteFileTool().needs_approval(path="main.py", content="print('hello')\n") is None


def test_a_patch_that_applies_shows_its_diff(project):
    request = PatchTool().needs_approval(path="main.py", old_string="hello", new_string="bye")
    assert request.reason == "Patch main.py (1 replacement(s))"
    assert "-print('hello')" in request.preview


def test_a_patch_that_cannot_apply_asks_nothing(project):
    patch = PatchTool()
    assert patch.needs_approval(path="main.py", old_string="nope", new_string="x") is None
    assert patch.needs_approval(path="missing.py", old_string="a", new_string="b") is None


def test_only_the_write_action_of_filesystem_asks(project):
    fs = FilesystemTool()
    assert fs.needs_approval(action="list") is None
    assert fs.needs_approval(action="read", path="main.py") is None
    assert fs.needs_approval(action="write", path="main.py") is None  # no content: execute fails
    request = fs.needs_approval(action="write", path="new.txt", content="x\n")
    assert request.reason == "Create new.txt" and "+x" in request.preview


# ---- the chat loop ----------------------------------------------------------------


def _write_call(path="out.txt", content="hi\n", call_id="w1"):
    return {"id": call_id, "name": "write_file", "arguments": {"path": path, "content": content}}


def _llm(monkeypatch, *responses):
    queue = list(responses)

    async def chat(messages, **_):
        return queue.pop(0) if queue else LLMResponse(content="done")

    async def complete(*_, **__):
        return "title"

    monkeypatch.setattr(chat_module.llm_router, "chat", chat)
    monkeypatch.setattr(chat_module.llm_router, "complete", complete)


@pytest.fixture
def ask_mode(monkeypatch):
    monkeypatch.setattr(settings, "APPROVAL_MODE", "ask")
    monkeypatch.setattr(settings, "APPROVAL_TIMEOUT_SECONDS", 5)


@pytest.fixture
def chat_in(tmp_path):
    user = storage.create_user(name="t", role="owner")
    session_id = storage.create_session(user["user_id"], project_root=str(tmp_path))["session_id"]
    return user["user_id"], session_id, tmp_path


async def _until(queue, kind):
    while True:
        event = await asyncio.wait_for(queue.get(), timeout=5)
        if event["type"] == kind:
            return event["payload"]


async def _run(user_id, session_id, *, answer=None, watching=True, content="go"):
    """Run a turn; `answer(request)` is called when an approval is requested."""
    queue = chat_loop.subscribe(session_id) if watching else None
    task = asyncio.create_task(
        chat_loop.run(user_id=user_id, session_id=session_id, content=content, role="owner")
    )
    seen = []
    try:
        if answer:
            request = await _until(queue, "ToolApprovalRequested")
            seen.append(request)
            answer(request)
        result = await asyncio.wait_for(task, timeout=10)
    finally:
        if queue:
            while not queue.empty():
                event = queue.get_nowait()
                if event["type"] == "ToolApprovalRequested" and not answer:
                    seen.append(event["payload"])
            chat_loop.unsubscribe(session_id, queue)
    return result, seen


def _tool_result(session_id):
    [row] = [m for m in storage.list_messages(session_id) if m["role"] == "tool"][-1:]
    return row


async def test_an_allowed_write_runs(monkeypatch, ask_mode, chat_in):
    user_id, sid, root = chat_in
    _llm(monkeypatch, LLMResponse(content=None, tool_calls=[_write_call()]))
    result, seen = await _run(
        user_id, sid, answer=lambda r: approval_broker.resolve(sid, r["call_id"], allow=True)
    )
    assert (root / "out.txt").read_text() == "hi\n"
    assert seen[0]["reason"] == "Create out.txt" and "+hi" in seen[0]["preview"]
    assert result["content"] == "done"


async def test_a_declined_write_does_not_run_and_the_model_hears_why(
    monkeypatch, ask_mode, chat_in
):
    user_id, sid, root = chat_in
    _llm(monkeypatch, LLMResponse(content=None, tool_calls=[_write_call()]))
    await _run(
        user_id,
        sid,
        answer=lambda r: approval_broker.resolve(
            sid, r["call_id"], allow=False, feedback="use notes.md instead"
        ),
    )
    assert not (root / "out.txt").exists()
    assert _tool_result(sid)["metadata"]["success"] is False
    assert "use notes.md instead" in _tool_result(sid)["content"]


async def test_allow_for_this_chat_stops_further_questions(monkeypatch, ask_mode, chat_in):
    user_id, sid, root = chat_in
    _llm(
        monkeypatch,
        LLMResponse(content=None, tool_calls=[_write_call("a.txt", "1\n", "w1")]),
        LLMResponse(content="first done"),
        LLMResponse(content=None, tool_calls=[_write_call("b.txt", "2\n", "w2")]),
        LLMResponse(content="second done"),
    )
    await _run(
        user_id,
        sid,
        answer=lambda r: approval_broker.resolve(sid, r["call_id"], allow=True, scope="chat"),
    )
    _, seen = await _run(user_id, sid, content="again")  # nobody answers: it must not ask
    assert seen == []
    assert (root / "a.txt").exists() and (root / "b.txt").exists()
    approval_broker.forget(sid)


async def test_unattended_chats_are_declined_not_hung(monkeypatch, ask_mode, chat_in):
    user_id, sid, root = chat_in
    _llm(monkeypatch, LLMResponse(content=None, tool_calls=[_write_call()]))
    await _run(user_id, sid, watching=False)
    assert not (root / "out.txt").exists()
    assert "nobody is attached" in _tool_result(sid)["content"]


async def test_a_question_nobody_answers_expires(monkeypatch, ask_mode, chat_in):
    monkeypatch.setattr(settings, "APPROVAL_TIMEOUT_SECONDS", 0.05)
    user_id, sid, root = chat_in
    _llm(monkeypatch, LLMResponse(content=None, tool_calls=[_write_call()]))
    queue = chat_loop.subscribe(sid)
    try:
        await asyncio.wait_for(
            chat_loop.run(user_id=user_id, session_id=sid, content="go", role="owner"), 10
        )
    finally:
        chat_loop.unsubscribe(sid, queue)
    assert not (root / "out.txt").exists()
    assert "in time" in _tool_result(sid)["content"]


async def test_stopping_the_chat_while_waiting_does_not_run_the_write(
    monkeypatch, ask_mode, chat_in
):
    user_id, sid, root = chat_in
    _llm(monkeypatch, LLMResponse(content=None, tool_calls=[_write_call()]))
    result, _ = await _run(user_id, sid, answer=lambda r: chat_loop.request_cancel(sid))
    assert result["cancelled"] is True
    assert not (root / "out.txt").exists()


@pytest.mark.parametrize(("mode", "written"), [("auto", True), ("deny", False)])
async def test_the_mode_can_skip_or_refuse_questions(monkeypatch, chat_in, mode, written):
    monkeypatch.setattr(settings, "APPROVAL_MODE", mode)
    user_id, sid, root = chat_in
    _llm(monkeypatch, LLMResponse(content=None, tool_calls=[_write_call()]))
    _, seen = await _run(user_id, sid)
    assert seen == []
    assert (root / "out.txt").exists() is written


async def test_reads_and_calculations_never_ask(monkeypatch, ask_mode, chat_in):
    user_id, sid, root = chat_in
    (root / "r.txt").write_text("x")
    calls = [
        {"id": "r1", "name": "read_file", "arguments": {"path": "r.txt"}},
        {"id": "r2", "name": "calculator", "arguments": {"expression": "1+1"}},
    ]
    _llm(monkeypatch, LLMResponse(content=None, tool_calls=calls))
    result, seen = await _run(user_id, sid)
    assert seen == [] and result["content"] == "done"


async def test_a_change_that_would_fail_anyway_is_not_asked_about(monkeypatch, ask_mode, chat_in):
    user_id, sid, root = chat_in
    bad = {
        "id": "p1",
        "name": "patch",
        "arguments": {"path": "nope.py", "old_string": "a", "new_string": "b"},
    }
    _llm(monkeypatch, LLMResponse(content=None, tool_calls=[bad]))
    _, seen = await _run(user_id, sid)
    assert seen == []


async def test_a_viewer_is_refused_without_being_asked(monkeypatch, ask_mode, chat_in):
    user = storage.create_user(name="v", role="viewer")
    sid = storage.create_session(user["user_id"], project_root=str(chat_in[2]))["session_id"]
    _llm(monkeypatch, LLMResponse(content=None, tool_calls=[_write_call()]))
    queue = chat_loop.subscribe(sid)
    try:
        await chat_loop.run(user_id=user["user_id"], session_id=sid, content="go", role="viewer")
        events = []
        while not queue.empty():
            events.append(queue.get_nowait()["type"])
    finally:
        chat_loop.unsubscribe(sid, queue)
    assert "ToolApprovalRequested" not in events
    assert not (chat_in[2] / "out.txt").exists()


# ---- the HTTP side ----------------------------------------------------------------


def _waiting_approval(session_id, call_id="http1"):
    loop = asyncio.new_event_loop()
    future = loop.create_task(_ask_for(session_id, call_id))
    return loop, future


async def _ask_for(session_id, call_id):
    return await approval_broker.request(
        session_id=session_id,
        call_id=call_id,
        tool="write_file",
        arguments={"path": "a.txt"},
        reason="Create a.txt",
        preview="+x",
        timeout=5,
    )


def test_pending_approvals_can_be_listed_and_answered_over_http():
    sid = storage.create_session(settings.DEFAULT_USER_ID)["session_id"]
    loop, task = _waiting_approval(sid)
    loop.run_until_complete(asyncio.sleep(0))
    listed = client.get(f"/sessions/{sid}/approvals").json()["approvals"]
    assert [(a["call_id"], a["reason"]) for a in listed] == [("http1", "Create a.txt")]
    response = client.post(
        f"/sessions/{sid}/approvals/http1", json={"allow": True, "scope": "chat"}
    )
    assert response.json() == {"resolved": True, "call_id": "http1"}
    decision = loop.run_until_complete(task)
    loop.close()
    assert decision.allow and decision.scope == "chat"
    approval_broker.forget(sid)


def test_answering_something_that_is_not_waiting_is_404():
    sid = storage.create_session(settings.DEFAULT_USER_ID)["session_id"]
    assert client.post(f"/sessions/{sid}/approvals/nope", json={"allow": True}).status_code == 404


def test_someone_elses_chat_has_no_approvals():
    assert client.get("/sessions/does-not-exist/approvals").status_code == 404
    assert (
        client.post("/sessions/does-not-exist/approvals/x", json={"allow": True}).status_code == 404
    )


def test_a_bad_answer_is_rejected():
    sid = storage.create_session(settings.DEFAULT_USER_ID)["session_id"]
    bad = client.post(f"/sessions/{sid}/approvals/x", json={"allow": True, "scope": "forever"})
    assert bad.status_code == 422
