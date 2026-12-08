import asyncio
import time

import regex

from app.schemas.tool_manifest import ToolManifest
from app.schemas.tool_result import ToolResult
from app.tools.base import BaseTool
from app.tools.files_common import iter_files, matches
from app.tools.workspace_paths import resolve_in_workspace, session_workspace

MAX_MATCHES = 100
MAX_FILE_BYTES = 1_000_000
MAX_LINE_CHARS = 200
MAX_PATTERN_CHARS = 500
MAX_FILES = 5000
DEADLINE_SECONDS = 10.0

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
    if len(pattern) > MAX_PATTERN_CHARS:
        raise ValueError(f"Pattern is longer than {MAX_PATTERN_CHARS} characters.")
    compiled = regex.compile(pattern, regex.IGNORECASE if ignore_case else 0)
    deadline = time.monotonic() + DEADLINE_SECONDS
    slow = f"Search took over {DEADLINE_SECONDS:g}s; simplify the pattern or narrow the path."
    searched = 0
    base = resolve_in_workspace(path)
    if not base.exists():
        raise FileNotFoundError(f"Path not found: {path}")
    found: list[str] = []
    for file_path, relative in iter_files(base, session_workspace()):
        if include and not matches(relative, include):
            continue
        searched += 1
        if searched > MAX_FILES:
            return found, True
        try:
            if file_path.stat().st_size > MAX_FILE_BYTES:
                continue
            data = file_path.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:1024]:
            continue
        for number, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
            # `regex` can abort catastrophic backtracking; `re` cannot.
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(slow)
            try:
                hit = compiled.search(line, timeout=remaining)
            except TimeoutError:
                raise TimeoutError(slow) from None
            if hit:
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
                output += "\n… stopped early (too many matches or files); narrow the search."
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
