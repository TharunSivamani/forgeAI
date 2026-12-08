from __future__ import annotations

from pathlib import Path

from app.core.config import settings
from app.storage.paths import paths
from app.tools import context as tool_context


def session_scratch_workspace() -> Path:
    """FORGE_HOME per-session scratch folder (uploads mirror, legacy fallback)."""
    user_id = tool_context.current_user_id() or settings.DEFAULT_USER_ID
    session_id = tool_context.current_session_id()
    if session_id:
        return paths.workspace_path(user_id, session_id)
    fallback = settings.forge_home / "workspace"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def resolve_project_root(raw: str | Path | None) -> Path | None:
    if not raw:
        return None
    root = Path(raw).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f"Project root does not exist or is not a directory: {root}")
    return root


def _configured_project_root() -> str | None:
    explicit = tool_context.current_project_root()
    if explicit:
        return str(explicit)
    user_id = tool_context.current_user_id() or settings.DEFAULT_USER_ID
    session_id = tool_context.current_session_id()
    if not session_id:
        return None
    from app.storage.db import storage

    session = storage.get_session(session_id)
    if not session or session.get("user_id") != user_id:
        return None
    meta = paths.read_json(paths.meta_path(user_id, session_id), {})
    return session.get("project_root") or meta.get("project_root")


def session_workspace() -> Path:
    """
    Active code root for tools: the project folder when one is set, otherwise the
    FORGE_HOME session scratch workspace.

    A project folder that has gone missing raises, so edits never land elsewhere.
    """
    configured = _configured_project_root()
    if configured:
        root = Path(configured).expanduser().resolve()
        if not root.is_dir():
            raise ValueError(
                f"The project folder {root} is missing. Restore it or open another folder."
            )
        return root
    return session_scratch_workspace()


def resolve_in_workspace(relative: str = ".") -> Path:
    root = session_workspace().resolve()
    candidate = (root / relative).resolve()
    if not candidate.is_relative_to(root):
        raise ValueError(f"Path '{relative}' escapes project/workspace root.")
    return candidate
