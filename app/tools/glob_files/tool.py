import asyncio
import time

from app.schemas.tool_manifest import ToolManifest
from app.schemas.tool_result import ToolResult
from app.tools.base import BaseTool
from app.tools.files_common import iter_files, matches
from app.tools.workspace_paths import resolve_in_workspace, session_workspace

MAX_RESULTS = 200

manifest = ToolManifest(
    name="glob",
    description=(
        "Find project files by name pattern, e.g. '*.py' or 'src/**/*.ts'. "
        "Use this instead of ls/find in terminal."
    ),
    keywords=["glob", "find file"],
    permissions=["filesystem.read"],
    parameters={
        "type": "object",
        "properties": {
            "pattern": {"type": "string", "description": "Glob pattern"},
            "path": {"type": "string", "description": "Folder to search (default '.')"},
        },
        "required": ["pattern"],
        "additionalProperties": False,
    },
)


def _search(pattern: str, path: str) -> tuple[list[str], bool]:
    base = resolve_in_workspace(path)
    if not base.exists():
        raise FileNotFoundError(f"Path not found: {path}")
    found: list[str] = []
    for _, relative in iter_files(base, session_workspace()):
        if matches(relative, pattern):
            if len(found) == MAX_RESULTS:
                return found, True
            found.append(relative)
    return found, False


class GlobTool(BaseTool):
    manifest = manifest

    async def execute(self, pattern: str, path: str = ".") -> ToolResult:
        start = time.perf_counter()
        try:
            found, truncated = await asyncio.to_thread(_search, pattern, path)
            output = "\n".join(found) or "No files matched."
            if truncated:
                output += f"\n… more than {MAX_RESULTS} matches; narrow the pattern."
            return ToolResult(
                success=True,
                output=output,
                execution_time=time.perf_counter() - start,
                metadata={"matches": len(found), "truncated": truncated},
            )
        except Exception as exc:  # noqa: BLE001
            return ToolResult(
                success=False, error=str(exc), execution_time=time.perf_counter() - start
            )
