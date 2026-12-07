"""Retry transient LLM failures with exponential backoff."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import httpx
import openai

from app.core.config import settings
from app.core.logger import logger
from app.llm.base import DeltaCallback, LLMResponse, StreamDelta

_RETRY_STATUS = {408, 429, 500, 502, 503, 504, 529}
BASE_DELAY_SECONDS = 1.0


def is_transient(exc: Exception) -> bool:
    # A read timeout already waited LLM_TIMEOUT_SECONDS; do not wait that long again.
    if isinstance(exc, (httpx.ReadTimeout, openai.APITimeoutError)):
        return False
    if isinstance(exc, (httpx.TransportError, openai.APIConnectionError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in _RETRY_STATUS
    if isinstance(exc, openai.APIStatusError):
        return exc.status_code in _RETRY_STATUS
    return False


async def with_retries(
    call: Callable[[DeltaCallback | None], Awaitable[LLMResponse]],
    on_delta: DeltaCallback | None,
) -> LLMResponse:
    """
    Run call(on_delta), retrying transient errors.

    Once any output has been streamed there is no retry, so text is never shown twice.
    """
    streamed = False

    async def tracked(delta: StreamDelta) -> None:
        nonlocal streamed
        streamed = True
        await on_delta(delta)

    attempt = 0
    while True:
        try:
            return await call(tracked if on_delta else None)
        except Exception as exc:
            if streamed or attempt >= settings.LLM_MAX_RETRIES or not is_transient(exc):
                raise
            delay = BASE_DELAY_SECONDS * 2**attempt
            attempt += 1
            logger.warning("LLM call failed (%s); retry %s in %.0fs", exc, attempt, delay)
            await asyncio.sleep(delay)
