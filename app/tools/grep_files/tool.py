import asyncio
import re
import time

from app.schemas.tool_manifest import ToolManifest
from app.schemas.tool_result import ToolResult
from app.tools.base import BaseTool
from app.tools.files_common import iter_files, matches
from app.tools.workspace_paths import resolve_in_workspace, session_workspace

MAX_MATCHES = 100
MAX_FILE_BYTES = 1_000_000
MAX_LINE_CHARS = 200

manifest = ToolManifest(
    name="grep",
    description=(
        "Search file contents in the project with a regular expression. "
        "Returns path:line: text. Use this to locate code before reading it."
    ),
    keywords=["grep", "search code"],
    permissions=["filesystem.read"],
    parameters={
        "type": "object",
        "properties": {
            "pattern": {"type": "string", "description": "Python regular expression"},
            "path": {"type": "string", "description": "File or folder to search (default '.')"},
            "include": {"type": "string", "description": "Only files matching this glob"},
            "ignore_case": {"type": "boolean", "default": False},
        },
        "required": ["pattern"],
        "additionalProperties": False,
    },
)


def _search(pattern: str, path: str, include: str | None, ignore_case: bool) -> tuple[list, bool]:
    regex = re.compile(pattern, re.IGNORECASE if ignore_case else 0)
    base = resolve_in_workspace(path)
    if not base.exists():
        raise FileNotFoundError(f"Path not found: {path}")
    found: list[str] = []
    for file_path, relative in iter_files(base, session_workspace()):
        if include and not matches(relative, include):
            continue
        try:
            if file_path.stat().st_size > MAX_FILE_BYTES:
                continue
            data = file_path.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:1024]:
            continue
        for number, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
            if regex.search(line):
                if len(found) == MAX_MATCHES:
                    return found, True
                found.append(f"{relative}:{number}: {line.strip()[:MAX_LINE_CHARS]}")
    return found, False


class GrepTool(BaseTool):
    manifest = manifest

    async def execute(
        self,
        pattern: str,
        path: str = ".",
        include: str | None = None,
        ignore_case: bool = False,
    ) -> ToolResult:
        start = time.perf_counter()
        try:
            found, truncated = await asyncio.to_thread(_search, pattern, path, include, ignore_case)
            output = "\n".join(found) or "No matches."
            if truncated:
                output += f"\n… stopped at {MAX_MATCHES} matches; narrow the search."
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
