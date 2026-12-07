"""glob, grep, diffs, partial reads and the environment prompt."""

import pytest

from app.agents.prompt import build_system_prompt
from app.tools.context import session_context_scope
from app.tools.glob_files.tool import GlobTool
from app.tools.grep_files.tool import GrepTool
from app.tools.patch.tool import PatchTool
from app.tools.read_file.tool import ReadFileTool
from app.tools.write_file.tool import WriteFileTool


@pytest.fixture
def project(sample_project):
    (sample_project / "node_modules").mkdir()
    (sample_project / "node_modules" / "dep.py").write_text("hello")
    with session_context_scope("local", "", str(sample_project)):
        yield sample_project


async def test_glob_matches_names_and_paths(project):
    assert (await GlobTool().execute("*.py")).output == "main.py\nsrc/app.py"
    assert (await GlobTool().execute("src/**/*.py")).output == "src/app.py"


async def test_grep_skips_dependencies(project):
    result = await GrepTool().execute("HELLO", ignore_case=True)
    assert result.output == "main.py:1: print('hello')"


@pytest.mark.parametrize("tool", [GlobTool(), GrepTool()])
async def test_search_cannot_leave_the_project(project, tool):
    result = await tool.execute("x", path="..")
    assert result.success is False


async def test_edits_return_a_diff(project):
    written = await WriteFileTool().execute("n.txt", "one\n")
    assert written.metadata["created"] is True
    patched = await PatchTool().execute("n.txt", "one", "two")
    assert "-one" in patched.metadata["diff"] and "+two" in patched.metadata["diff"]


async def test_partial_read_says_how_much_is_left(project):
    (project / "long.txt").write_text("\n".join(str(i) for i in range(10)))
    result = await ReadFileTool().execute("long.txt", limit=3)
    assert "showing lines 1-3 of 10" in result.output


def test_prompt_describes_the_project(sample_project):
    (sample_project / ".git").mkdir()
    (sample_project / ".git" / "HEAD").write_text("ref: refs/heads/feature/x\n")
    prompt = build_system_prompt(str(sample_project))
    assert "Git branch: feature/x" in prompt
    assert "src/" in prompt and "README.md" in prompt
