"""Shared helpers for tools that walk or edit project files."""

from __future__ import annotations

import difflib
import fnmatch
import os
from collections.abc import Iterator
from pathlib import Path

SKIP_DIRS = {
    ".git",
    ".mypy_cache",
    ".next",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "venv",
}
MAX_DIFF_CHARS = 4000


def iter_files(base: Path, root: Path) -> Iterator[tuple[Path, str]]:
    """Yield (path, path relative to root) for files under base, skipping noise."""
    root = root.resolve()
    if base.is_file():
        yield base, base.relative_to(root).as_posix()
        return
    for folder, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            path = Path(folder) / name
            # A symlink must not lead the tool outside the project.
            if path.is_symlink() and not path.resolve().is_relative_to(root):
                continue
            yield path, path.relative_to(root).as_posix()


def matches(relative: str, pattern: str) -> bool:
    """
    Glob match on a relative path. A pattern without "/" matches the file name;
    "**/" also matches zero directories.
    """
    if "/" not in pattern:
        return fnmatch.fnmatch(relative.rsplit("/", 1)[-1], pattern)
    return fnmatch.fnmatch(relative, pattern) or fnmatch.fnmatch(
        relative, pattern.replace("**/", "")
    )


def unified_diff(before: str, after: str, path: str) -> str:
    diff = "\n".join(
        difflib.unified_diff(
            before.splitlines(),
            after.splitlines(),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
            lineterm="",
        )
    )
    if len(diff) > MAX_DIFF_CHARS:
        return diff[:MAX_DIFF_CHARS] + "\n… diff truncated"
    return diff
