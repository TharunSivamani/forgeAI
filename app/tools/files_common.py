"""Shared helpers for tools that walk or edit project files."""

from __future__ import annotations

import difflib
import fnmatch
import os
import stat
import tempfile
from collections.abc import Iterator
from pathlib import Path

from app.core.config import settings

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
# mkstemp creates private files; new project files should get the usual mode.
_UMASK = os.umask(0)
os.umask(_UMASK)


def read_exact(path: Path, errors: str = "strict") -> str:
    """The file's text with its line endings untouched."""
    return path.read_bytes().decode("utf-8", errors=errors)


def match_newlines(text: str, existing: str) -> str:
    """Give text the same line endings as the existing content."""
    unix = text.replace("\r\n", "\n")
    return unix.replace("\n", "\r\n") if "\r\n" in existing else unix


def write_atomic(path: Path, text: str) -> None:
    """
    Write exactly these characters, replacing the file in one step so a crash
    cannot leave it half written.
    """
    data = text.encode("utf-8")
    if len(data) > settings.MAX_WRITE_BYTES:
        raise ValueError(f"Content exceeds the {settings.MAX_WRITE_BYTES} byte write limit.")
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else None
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".forge-", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        if mode is not None:
            os.chmod(temporary, mode)
        else:
            os.chmod(temporary, 0o666 & ~_UMASK)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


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
