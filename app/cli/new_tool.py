"""`forge new-tool <name>`: create a tool package that the loader will pick up."""

from __future__ import annotations

import re
from pathlib import Path

import app.tools

_NAME = re.compile(r"^[a-z][a-z0-9_]*$")

_INIT = """from app.tools.{name}.tool import {cls}

tool = {cls}()
"""

_TOOL = """import time

from app.schemas.tool_manifest import ToolManifest
from app.schemas.tool_result import ToolResult
from app.tools.base import BaseTool

manifest = ToolManifest(
    name="{name}",
    description="TODO: say what this does and when the model should use it.",
    keywords=["{name}"],
    # Roles other than owner/admin need this added in app/runtime/permissions.py
    permissions=["{name}.execute"],
    parameters={{
        "type": "object",
        "properties": {{
            "text": {{"type": "string", "description": "TODO"}},
        }},
        "required": ["text"],
        "additionalProperties": False,
    }},
)


class {cls}(BaseTool):
    manifest = manifest

    async def execute(self, text: str) -> ToolResult:
        start = time.perf_counter()
        try:
            return ToolResult(
                success=True,
                output=text,
                execution_time=time.perf_counter() - start,
            )
        except Exception as exc:  # noqa: BLE001
            return ToolResult(
                success=False, error=str(exc), execution_time=time.perf_counter() - start
            )
"""


def create_tool(name: str, tools_dir: Path | None = None) -> Path:
    """Write the package and return its folder. Raises ValueError or FileExistsError."""
    if not _NAME.match(name):
        raise ValueError("Use lowercase letters, digits and underscores, starting with a letter.")
    folder = (tools_dir or Path(app.tools.__path__[0])) / name
    if folder.exists() or folder.with_suffix(".py").exists():
        raise FileExistsError(f"{folder.name} already exists")
    cls = "".join(part.capitalize() for part in name.split("_")) + "Tool"
    folder.mkdir()
    (folder / "__init__.py").write_text(_INIT.format(name=name, cls=cls), encoding="utf-8")
    (folder / "tool.py").write_text(_TOOL.format(name=name, cls=cls), encoding="utf-8")
    return folder
