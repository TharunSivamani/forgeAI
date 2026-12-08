"""Identity, execution limits, resource caps, file writes and history budgets."""

import importlib
import json
import os
import time

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.agents import chat_loop as module
from app.core.config import Settings, settings
from app.main import app
from app.runtime.sandbox import child_environment, sandbox_manager
from app.schemas.tool_result import ToolResult
from app.storage.db import storage
from app.tools.calculator.tool import CalculatorTool
from app.tools.context import session_context_scope
from app.tools.patch.tool import PatchTool
from app.tools.python.tool import PythonTool
from app.tools.read_file.tool import ReadFileTool
from app.tools.terminal.tool import TerminalTool
from app.tools.write_file.tool import WriteFileTool


def _project(path):
    return session_context_scope(user_id="local", session_id="review", project_root=str(path))


def test_request_cannot_choose_its_user():
    storage.ensure_default_user()
    other = storage.create_user(name="o", role="owner")["user_id"]
    client = TestClient(app)
    created = client.post("/sessions", json={"user_id": other}, headers={"X-Forge-User": other})
    assert created.json()["user_id"] == settings.DEFAULT_USER_ID

    theirs = storage.create_session(other)["session_id"]
    reply = client.post(f"/sessions/{theirs}/chat", json={"content": "hi", "user_id": other})
    assert reply.status_code == 404


def test_commands_do_not_see_secrets(monkeypatch):
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "API_KEY", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(name, "secret")
    monkeypatch.setenv("MY_TOOL_HOME", "x")
    env = child_environment()
    assert "secret" not in env.values()
    assert "MY_TOOL_HOME" not in env
    assert "PATH" in {name.upper() for name in env}
    monkeypatch.setattr(settings, "SANDBOX_ENV_PASSTHROUGH", "MY_TOOL_HOME")
    assert child_environment()["MY_TOOL_HOME"] == "x"


async def test_script_output_has_no_api_key(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-should-not-leak")
    monkeypatch.setattr(settings, "SANDBOX_BACKEND", "local")
    async with _project(tmp_path):
        result = await PythonTool().execute(
            "import os\nprint(os.environ.get('OPENAI_API_KEY'))", mode="script"
        )
    assert result.success and result.output == "None"


async def test_host_execution_needs_permission(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "ALLOW_LOCAL_EXEC", None)
    monkeypatch.setattr(settings, "SANDBOX_BACKEND", "local")
    monkeypatch.setattr(sandbox_manager, "local_exec_default", False)  # the API server
    async with _project(tmp_path):
        for result in (
            await TerminalTool().execute("echo hi"),
            await PythonTool().execute("print(1)", mode="script"),
        ):
            assert not result.success and "ALLOW_LOCAL_EXEC" in result.error
        # The restricted evaluator needs no permission.
        assert (await PythonTool().execute("1 + 1")).output == 2

        monkeypatch.setattr(sandbox_manager, "local_exec_default", True)  # the CLI
        assert (await TerminalTool().execute("echo hi")).success


def test_unknown_sandbox_backend_fails():
    with pytest.raises(ValidationError):
        Settings(SANDBOX_BACKEND="docer")
    assert Settings(SANDBOX_BACKEND=" Docker ").SANDBOX_BACKEND == "docker"


@pytest.mark.parametrize(
    "expression",
    [
        "9**9**9",
        "factorial(10**9)",
        "pow(10, 10**8)",
        "[0] * 10**9",
        "round(1, -10**9)",
        "1+" * 600 + "1",
    ],
)
async def test_calculator_refuses_runaway_work(expression):
    started = time.monotonic()
    assert not (await CalculatorTool().execute(expression)).success
    assert not (await PythonTool().execute(expression)).success
    assert time.monotonic() - started < 2


async def test_grep_gives_up_on_catastrophic_patterns(monkeypatch, tmp_path):
    # The package also exports an instance named `tool`, so import the module itself.
    grep_module = importlib.import_module("app.tools.grep_files.tool")
    monkeypatch.setattr(grep_module, "DEADLINE_SECONDS", 1.0)
    (tmp_path / "a.txt").write_text("a" * 5000 + "!\n")
    started = time.monotonic()
    async with _project(tmp_path):
        result = await grep_module.GrepTool().execute(r"(a|a?)+$")
    assert time.monotonic() - started < 5
    assert result.success or "simplify" in result.error


async def test_edits_keep_crlf_line_endings(tmp_path):
    target = tmp_path / "a.txt"
    target.write_bytes(b"one\r\ntwo\r\n")
    async with _project(tmp_path):
        assert (await PatchTool().execute("a.txt", "one\ntwo", "1\n2")).success
        assert target.read_bytes() == b"1\r\n2\r\n"
        assert (await WriteFileTool().execute("a.txt", "x\ny\n")).success
        assert target.read_bytes() == b"x\r\ny\r\n"
        assert (await WriteFileTool().execute("new.txt", "x\ny\n")).success
        assert (tmp_path / "new.txt").read_bytes() == b"x\ny\n"


async def test_failed_write_leaves_the_file_alone(monkeypatch, tmp_path):
    target = tmp_path / "a.txt"
    target.write_text("original")

    def broken(*_):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", broken)
    async with _project(tmp_path):
        assert not (await WriteFileTool().execute("a.txt", "new")).success
    assert target.read_text() == "original"
    assert list(tmp_path.iterdir()) == [target]


async def test_write_and_read_limits(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "MAX_WRITE_BYTES", 10)
    (tmp_path / "long.txt").write_text("".join(f"line {i}\n" for i in range(1000)))
    async with _project(tmp_path):
        assert not (await WriteFileTool().execute("big.txt", "x" * 11)).success
        result = await ReadFileTool().execute("long.txt", offset=5, limit=2)
    assert result.output.startswith("5|line 4\n6|line 5")
    assert result.metadata["total_lines"] == 1000


async def test_missing_project_folder_is_an_error(tmp_path):
    async with _project(tmp_path / "gone"):
        result = await WriteFileTool().execute("a.txt", "x")
    assert not result.success and "missing" in result.error


@pytest.mark.parametrize("filler", ["x", '"', "\\", "\n", "é", "\x00"])
def test_stored_tool_results_stay_under_the_cap(filler):
    result = ToolResult(
        success=False,
        output=filler * 50_000,
        error=filler * 5000,
        metadata={"diff": filler * 5000},
    )
    text = module._serialize_result(result)
    assert len(text) <= module._TOOL_RESULT_MAX_CHARS
    assert json.loads(text)["success"] is False


def test_only_recent_images_are_sent(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "IMAGE_HISTORY_LIMIT", 2)
    storage.ensure_default_user()
    session_id = storage.create_session("local")["session_id"]
    image = tmp_path / "a.png"
    image.write_bytes(b"png")
    for index in range(4):
        storage.add_message(
            session_id=session_id,
            user_id="local",
            role="user",
            content=f"m{index}",
            metadata={"attachments": [{"name": "a.png", "kind": "image", "path": str(image)}]},
        )
    messages = module.chat_loop._history_as_messages(session_id, user_id="local")
    assert [bool(m.get("images")) for m in messages] == [False, False, True, True]
    assert "not re-sent" in messages[0]["content"]


def test_unsubscribe_drops_the_session_entry():
    queue = module.chat_loop.subscribe("temp")
    module.chat_loop.unsubscribe("temp", queue)
    assert "temp" not in module.chat_loop._queues


def test_search_looks_inside_messages():
    storage.ensure_default_user()
    session_id = storage.create_session("local", title="Untitled")["session_id"]
    storage.add_message(
        session_id=session_id, user_id="local", role="user", content="the zebra_100% plan"
    )
    client = TestClient(app)

    def search(text):
        return client.get("/sessions/search", params={"q": text}).json()["session_ids"]

    assert session_id in search("zebra_100%")
    assert session_id not in search("zebraX100")
