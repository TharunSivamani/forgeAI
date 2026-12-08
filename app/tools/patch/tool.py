import time

from app.core.config import settings
from app.schemas.tool_manifest import ToolManifest
from app.schemas.tool_result import ToolResult
from app.tools.base import ApprovalRequest, BaseTool
from app.tools.files_common import match_newlines, read_exact, unified_diff, write_atomic
from app.tools.workspace_paths import resolve_in_workspace

manifest = ToolManifest(
    name="patch",
    description=(
        "Exact string replace in a project file: replace old_string with new_string. "
        "Prefer this over sed/awk. old_string must match uniquely unless replace_all is true."
    ),
    keywords=["patch", "replace", "edit", "diff"],
    permissions=["patch"],
    parameters={
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative path of the file to patch",
            },
            "old_string": {
                "type": "string",
                "description": "Exact text to find in the file (must be unique unless replace_all)",
            },
            "new_string": {
                "type": "string",
                "description": "Replacement text",
            },
            "replace_all": {
                "type": "boolean",
                "description": "If true, replace every occurrence; if false, require a unique match",
                "default": False,
            },
        },
        "required": ["path", "old_string", "new_string"],
        "additionalProperties": False,
    },
)


def _plan_patch(path: str, old_string: str, new_string: str, replace_all: bool):
    """(target, text_before, text_after, count) or raises why the patch cannot apply."""
    target = resolve_in_workspace(path)
    if not target.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    if target.stat().st_size > settings.MAX_WRITE_BYTES:
        raise ValueError("File is too large to patch.")
    text = read_exact(target)
    # The model writes "\n"; match the file's own line endings.
    old_string = match_newlines(old_string, text)
    new_string = match_newlines(new_string, text)
    if old_string not in text:
        raise ValueError("old_string not found in file.")
    count = text.count(old_string)
    if not replace_all and count > 1:
        raise ValueError(f"old_string found {count} times; set replace_all=true or make it unique.")
    updated = (
        text.replace(old_string, new_string)
        if replace_all
        else text.replace(old_string, new_string, 1)
    )
    return target, text, updated, count


class PatchTool(BaseTool):
    manifest = manifest

    def needs_approval(
        self, path: str, old_string: str, new_string: str, replace_all: bool = False
    ) -> ApprovalRequest | None:
        try:
            _target, text, updated, count = _plan_patch(path, old_string, new_string, replace_all)
        except (ValueError, OSError):
            return None  # execute fails the same way and changes nothing
        if text == updated:
            return None
        return ApprovalRequest(
            reason=f"Patch {path} ({count if replace_all else 1} replacement(s))",
            preview=unified_diff(text, updated, path),
        )

    async def execute(
        self,
        path: str,
        old_string: str,
        new_string: str,
        replace_all: bool = False,
    ) -> ToolResult:
        start = time.perf_counter()
        try:
            target, text, updated, count = _plan_patch(path, old_string, new_string, replace_all)
            write_atomic(target, updated)
            return ToolResult(
                success=True,
                output=f"Patched {path} ({count if replace_all else 1} replacement(s))",
                execution_time=time.perf_counter() - start,
                metadata={
                    "path": path,
                    "replacements": count if replace_all else 1,
                    "diff": unified_diff(text, updated, path),
                },
            )
        except Exception as exc:  # noqa: BLE001
            return ToolResult(
                success=False,
                error=str(exc),
                execution_time=time.perf_counter() - start,
            )
