import time

from app.core.config import settings
from app.schemas.tool_manifest import ToolManifest
from app.schemas.tool_result import ToolResult
from app.tools.base import BaseTool
from app.tools.files_common import match_newlines, read_exact, unified_diff, write_atomic
from app.tools.workspace_paths import resolve_in_workspace

manifest = ToolManifest(
    name="write_file",
    description=(
        "Create or overwrite a file with full content under the project/workspace root. "
        "Prefer this over echo/heredoc in terminal. Creates parent directories as needed."
    ),
    keywords=["write", "save", "create file", "edit"],
    permissions=["write_file"],
    parameters={
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative path from project root for the file to write",
            },
            "content": {
                "type": "string",
                "description": "Full file contents to write (UTF-8 text)",
            },
        },
        "required": ["path", "content"],
        "additionalProperties": False,
    },
)


class WriteFileTool(BaseTool):
    manifest = manifest

    async def execute(self, path: str, content: str) -> ToolResult:
        start = time.perf_counter()
        try:
            target = resolve_in_workspace(path)
            existed = target.is_file()
            too_big = existed and target.stat().st_size > settings.MAX_WRITE_BYTES
            before = read_exact(target, "replace") if existed and not too_big else ""
            if before:
                content = match_newlines(content, before)
            write_atomic(target, content)
            return ToolResult(
                success=True,
                output=f"Wrote {len(content)} characters to {path}",
                execution_time=time.perf_counter() - start,
                metadata={
                    "path": path,
                    "bytes": len(content.encode("utf-8")),
                    "created": not existed,
                    "diff": unified_diff(before, content, path),
                },
            )
        except Exception as exc:  # noqa: BLE001
            return ToolResult(
                success=False,
                error=str(exc),
                execution_time=time.perf_counter() - start,
            )
