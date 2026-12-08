"""Dependencies shared by the API routers."""

from __future__ import annotations

from fastapi import Depends, Header, HTTPException

from app.core.config import settings
from app.storage.db import storage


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
