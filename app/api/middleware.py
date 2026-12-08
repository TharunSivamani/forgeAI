"""Tag each request with an id, returned as X-Request-ID and added to log lines."""

from __future__ import annotations

from uuid import uuid4

from fastapi import HTTPException
from fastapi.responses import JSONResponse

from app.core.logger import logger, request_id


class RequestIdMiddleware:
    # Plain ASGI so streaming responses and context variables behave normally.
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        current = uuid4().hex[:8]
        token = request_id.set(current)

        async def send_with_id(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", current.encode()))
                headers.append((b"referrer-policy", b"no-referrer"))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            logger.exception("%s %s failed", scope["method"], scope["path"])
            raise
        finally:
            request_id.reset(token)


class BodyLimitMiddleware:
    """
    Reject oversized request bodies while they arrive.

    Multipart bodies are parsed before the route (and the API key check) runs,
    so a limit inside the handler is too late.
    """

    def __init__(self, app, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        too_large = f"Request body exceeds {self.max_bytes} bytes"
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > self.max_bytes:
            response = JSONResponse({"detail": too_large}, status_code=413)
            await response(scope, receive, send)
            return

        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > self.max_bytes:
                raise HTTPException(status_code=413, detail=too_large)
            return message

        await self.app(scope, limited_receive, send)
