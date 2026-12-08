from __future__ import annotations

import hashlib
import hmac
import secrets

from fastapi import Header, HTTPException, Request

from app.core.config import settings

SESSION_COOKIE = "forge_session"


def session_token(api_key: str) -> str:
    """Derived from the key, so the cookie never contains the key itself."""
    return hmac.new(api_key.encode(), b"forge-session", hashlib.sha256).hexdigest()


async def require_api_key(
    request: Request,
    x_api_key: str | None = Header(default=None),
) -> None:
    """
    Optional API key gate. Disabled when settings.API_KEY is unset.
    """
    expected_key = settings.get_api_key()
    if not expected_key:
        return
    if x_api_key and secrets.compare_digest(x_api_key.encode(), expected_key.encode()):
        return
    # EventSource, <img> and download links cannot set headers. The cookie is only
    # accepted for GET, so it cannot be used to change anything.
    cookie = request.cookies.get(SESSION_COOKIE, "")
    if request.method == "GET" and secrets.compare_digest(
        cookie.encode(), session_token(expected_key).encode()
    ):
        return
    raise HTTPException(status_code=401, detail="Invalid or missing API key.")
