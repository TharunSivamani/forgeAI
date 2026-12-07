from __future__ import annotations

import secrets

from fastapi import Header, HTTPException, Request

from app.core.config import settings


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
    # EventSource and plain download links cannot set headers, so GET may use ?api_key=.
    if not x_api_key and request.method == "GET":
        x_api_key = request.query_params.get("api_key")
    if not secrets.compare_digest((x_api_key or "").encode(), expected_key.encode()):
        raise HTTPException(status_code=401, detail="Invalid or missing API key.")
