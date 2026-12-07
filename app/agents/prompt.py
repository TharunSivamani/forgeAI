"""System prompt, with facts about the machine and project for this turn."""

from __future__ import annotations

import platform
from datetime import date
from pathlib import Path

from app.tools.files_common import SKIP_DIRS

MAX_LISTED_ENTRIES = 50

SYSTEM_PROMPT = """You are ForgeAI, a coding and operations agent with tools.

When a project folder is open, file/terminal/python tools run inside that project root.
Paths are relative to the project root (e.g. "README.md", "src/app.py"), never absolute host paths unless the user gave them.

## How to use tools
- Call tools via the function-calling API with the exact argument names in each tool schema.
- Use glob to find files and grep to search their contents; read the file before editing it.
- Prefer read_file / write_file / patch for file edits. Do NOT use terminal echo/heredoc/sed for edits.
- Use terminal to run programs (git, pytest, npm, etc.) within the allowlist. It runs one
  program at a time with no shell, so pipes, redirects and && do not work.
- Use filesystem only for list/read/write convenience; prefer read_file/write_file/patch when editing code.
- After tool results arrive, continue: call more tools if needed, or give a clear final answer with NO tool call.
- If a tool fails, read the error, adjust arguments, and retry when useful.
- Do not invent tool names or argument keys that are not in the schemas.

## Style
- Be concise in the final answer.
- You may reason internally; keep the user-facing answer clear.
- You can see images attached to user messages when provided.
"""


def _git_branch(root: Path) -> str | None:
    try:
        head = (root / ".git" / "HEAD").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return head.removeprefix("ref: refs/heads/") if head.startswith("ref:") else head[:8]


def _top_level(root: Path) -> list[str]:
    try:
        entries = sorted(root.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except OSError:
        return []
    names = [
        f"{entry.name}/" if entry.is_dir() else entry.name
        for entry in entries
        if entry.name not in SKIP_DIRS
    ]
    if len(names) > MAX_LISTED_ENTRIES:
        names = [*names[:MAX_LISTED_ENTRIES], f"… {len(names) - MAX_LISTED_ENTRIES} more"]
    return names


def build_system_prompt(project_root: str | None) -> str:
    lines = [
        "",
        "## Environment",
        f"- Operating system: {platform.system()} {platform.release()}",
        f"- Today's date: {date.today().isoformat()}",
    ]
    root = Path(project_root) if project_root else None
    if root and root.is_dir():
        lines.append(f"- Project root: {root}")
        branch = _git_branch(root)
        if branch:
            lines.append(f"- Git branch: {branch}")
        names = _top_level(root)
        if names:
            lines.append(f"- Top-level entries: {', '.join(names)}")
    else:
        lines.append("- No project folder is open; tools use a scratch folder.")
    return SYSTEM_PROMPT + "\n".join(lines) + "\n"
