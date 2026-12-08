import time

from app.schemas.tool_manifest import ToolManifest
from app.schemas.tool_result import ToolResult
from app.tools.base import BaseTool
from app.tools.workspace_paths import resolve_in_workspace

MAX_FILE_BYTES = 20_000_000
MAX_LINE_CHARS = 2000

manifest = ToolManifest(
    name="read_file",
    description=(
        "Read a text file from the project/workspace root. "
        "Prefer this over cat/type in terminal. Returns numbered lines."
    ),
    keywords=["read", "file", "open", "cat"],
    permissions=["read_file"],
    parameters={
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative path from project root, e.g. README.md or src/app.py",
            },
            "offset": {
                "type": "integer",
                "description": "1-based line number to start reading (default 1)",
                "default": 1,
                "minimum": 1,
            },
            "limit": {
                "type": "integer",
                "description": "Max number of lines to return (default 400)",
                "default": 400,
                "minimum": 1,
            },
        },
        "required": ["path"],
        "additionalProperties": False,
    },
)


class ReadFileTool(BaseTool):
    manifest = manifest

    async def execute(self, path: str, offset: int = 1, limit: int = 400) -> ToolResult:
        start = time.perf_counter()
        try:
            target = resolve_in_workspace(path)
            if not target.is_file():
                raise FileNotFoundError(f"File not found: {path}")
            if target.stat().st_size > MAX_FILE_BYTES:
                raise ValueError(
                    f"File is larger than {MAX_FILE_BYTES // 1_000_000} MB; use grep to search it."
                )
            start_idx = max(offset - 1, 0)
            chunk: list[str] = []
            total = 0
            # Line by line, so only the requested slice is held in memory.
            with target.open(encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    if start_idx <= total < start_idx + limit:
                        chunk.append(line.rstrip("\n")[:MAX_LINE_CHARS])
                    total += 1
            numbered = "\n".join(f"{start_idx + i + 1}|{line}" for i, line in enumerate(chunk))
            end = start_idx + len(chunk)
            if start_idx or end < total:
                numbered += (
                    f"\n… showing lines {start_idx + 1}-{end} of {total}; "
                    "use offset/limit to read more."
                )
            return ToolResult(
                success=True,
                output=numbered,
                execution_time=time.perf_counter() - start,
                metadata={"path": path, "lines": len(chunk), "total_lines": total},
            )
        except Exception as exc:  # noqa: BLE001
            return ToolResult(
                success=False,
                error=str(exc),
                execution_time=time.perf_counter() - start,
            )
