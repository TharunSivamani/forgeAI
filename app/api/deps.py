"""Dependencies shared by the API routers."""

from __future__ import annotations

from pathlib import Path

from fastapi import Depends, Header, HTTPException, Request

from app.core.config import settings
from app.storage.db import storage

_LOOPBACK = {"127.0.0.1", "::1", "localhost"}
_PROXY_HEADERS = ("x-forwarded-for", "forwarded", "x-real-ip")


def default_project_root(request: Request) -> str | None:
    """The folder a new chat opens in when the caller does not name one.

    DEFAULT_PROJECT_ROOT when set: that is a deliberate choice. Otherwise the folder the
    server was started from, but only for a caller on this machine reaching a server bound
    to loopback, so a shared or proxied server never opens its own folder for someone else.
    """
    if settings.DEFAULT_PROJECT_ROOT:
        folder = Path(settings.DEFAULT_PROJECT_ROOT).expanduser()
    else:
        client = request.client.host if request.client else ""
        proxied = any(name in request.headers for name in _PROXY_HEADERS)
        if settings.HOST not in _LOOPBACK or client not in _LOOPBACK or proxied:
            return None
        folder = Path(settings.LAUNCH_DIR).expanduser() if settings.LAUNCH_DIR else Path.cwd()
    return str(folder.resolve()) if folder.is_dir() else None


def resolve_user_id(x_forge_user: str | None = Header(default=None)) -> str:
    """
    The user a request acts as. There are no per-user logins yet, so this is the
    local user unless development identity switching is turned on.
    """
    if settings.ALLOW_DEV_IDENTITY and x_forge_user:
        return x_forge_user
    return settings.DEFAULT_USER_ID


def get_owned_session(session_id: str, user_id: str = Depends(resolve_user_id)) -> dict:
    """The session, or 404 if it is missing or belongs to someone else."""
    session = storage.get_session(session_id)
    if not session or session["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Session not found")
    return session
