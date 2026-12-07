"""Tag each request with an id, returned as X-Request-ID and added to log lines."""

from __future__ import annotations

from uuid import uuid4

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
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            logger.exception("%s %s failed", scope["method"], scope["path"])
            raise
        finally:
            request_id.reset(token)
