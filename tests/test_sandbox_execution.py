"""Command parsing and execution: quoting, Windows shims, timeouts, Docker cleanup."""

import asyncio
import os
import sys
import time
from unittest.mock import patch

import pytest

from app.core.config import settings
from app.runtime import sandbox
from app.tools.context import session_context_scope
from app.tools.python.tool import PythonTool
from app.tools.terminal.tool import TerminalTool, _split_command


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "SANDBOX_BACKEND", "local")
    with session_context_scope("local", "", str(tmp_path)):
        yield tmp_path


def test_quotes_are_removed():
    for windows in (True, False):
        argv = _split_command('git commit -m "two words"', windows=windows)
        assert argv == ["git", "commit", "-m", "two words"]


def test_backslashes_depend_on_platform():
    assert _split_command(r"cat src\app.py", windows=True) == ["cat", r"src\app.py"]
    assert _split_command(r"cat a\ b", windows=False) == ["cat", "a b"]


async def test_quoted_argument_reaches_the_program(project):
    (project / "args.py").write_text("import sys; print(sys.argv[1])")
    result = await TerminalTool().execute('python args.py "two words"')
    assert result.output == "two words", result.error


@pytest.mark.skipif(os.name != "nt", reason="cmd.exe behaviour")
async def test_windows_builtin_runs_and_refuses_injection(project):
    (project / "seen.txt").write_text("x")
    listing = await TerminalTool().execute("dir /b")
    # A dir.exe on PATH (Git Bash) is used as-is and does not understand /b.
    if listing.success:
        assert "seen.txt" in listing.output
    with patch.object(sandbox.shutil, "which", return_value=None):
        with pytest.raises(PermissionError):
            sandbox._adapt_argv_for_windows(["dir", "a&whoami"])


async def test_timeout_kills_child_processes(project, monkeypatch):
    monkeypatch.setattr(settings, "TERMINAL_TIMEOUT_SECONDS", 1)
    (project / "child.py").write_text("import time; time.sleep(30)")
    (project / "parent.py").write_text(
        "import subprocess, sys\nsubprocess.run([sys.executable, 'child.py'])"
    )
    start = time.monotonic()
    result = await TerminalTool().execute("python parent.py")
    assert result.success is False
    assert "timed out" in result.error
    # A surviving child would hold the pipes open for 30s.
    assert time.monotonic() - start < 15


async def test_script_imports_project_and_leaves_no_file(project):
    (project / "mymod.py").write_text("VALUE = 41")
    result = await PythonTool().execute("import mymod\nprint(mymod.VALUE + 1)", mode="script")
    assert result.output == "42", result.error
    assert [p.name for p in project.iterdir() if p.is_file()] == ["mymod.py"]


async def test_docker_timeout_kills_the_container(tmp_path):
    commands = []
    real_exec = asyncio.create_subprocess_exec

    async def fake_exec(*argv, **kwargs):
        commands.append(argv)
        script = "import time; time.sleep(30)" if argv[1] == "run" else "pass"
        return await real_exec(sys.executable, "-c", script, **kwargs)

    with patch.object(sandbox.shutil, "which", return_value="docker"):
        with patch.object(sandbox.asyncio, "create_subprocess_exec", fake_exec):
            result = await sandbox.SandboxManager().execute(
                ["true"], workdir=tmp_path, timeout=1, backend="docker"
            )

    assert result.exit_code == 124
    run, kill = commands
    assert kill[:2] == ("docker", "kill")
    assert kill[2] == run[run.index("--name") + 1]


def test_docker_needs_a_running_daemon():
    manager = sandbox.SandboxManager()
    with patch.object(sandbox.shutil, "which", return_value="docker"):
        with patch.object(sandbox.subprocess, "run") as run:
            run.return_value.returncode = 1
            assert manager.docker_available() is False
            assert manager.docker_available() is False
    assert run.call_count == 1  # cached
