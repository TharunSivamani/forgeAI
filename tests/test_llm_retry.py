import httpx
import pytest

from app.core.config import settings
from app.llm import retry
from app.llm.base import LLMResponse, StreamDelta


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr(retry, "BASE_DELAY_SECONDS", 0)


def _status_error(code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "http://x")
    return httpx.HTTPStatusError(
        "bad", request=request, response=httpx.Response(code, request=request)
    )


def _failing(*errors):
    calls = []
    remaining = list(errors)

    async def call(on_delta):
        calls.append(1)
        if remaining:
            raise remaining.pop(0)
        return LLMResponse(content="ok")

    return call, calls


async def test_transient_errors_are_retried():
    call, calls = _failing(_status_error(429), httpx.ConnectError("down"))
    assert (await retry.with_retries(call, None)).content == "ok"
    assert len(calls) == 3


async def test_gives_up_after_the_limit():
    call, calls = _failing(*[_status_error(503)] * 5)
    with pytest.raises(httpx.HTTPStatusError):
        await retry.with_retries(call, None)
    assert len(calls) == settings.LLM_MAX_RETRIES + 1


async def test_client_errors_are_not_retried():
    call, calls = _failing(_status_error(401))
    with pytest.raises(httpx.HTTPStatusError):
        await retry.with_retries(call, None)
    assert len(calls) == 1


async def test_no_retry_after_output_was_streamed():
    calls = []

    async def call(on_delta):
        calls.append(1)
        await on_delta(StreamDelta(content="partial"))
        raise httpx.ConnectError("dropped")

    async def sink(_):
        pass

    with pytest.raises(httpx.ConnectError):
        await retry.with_retries(call, sink)
    assert len(calls) == 1


def test_cost_needs_prices(monkeypatch):
    assert settings.estimate_cost(1000, 1000) is None
    monkeypatch.setattr(settings, "LLM_PRICE_INPUT_PER_MTOK", 2.0)
    monkeypatch.setattr(settings, "LLM_PRICE_OUTPUT_PER_MTOK", 10.0)
    assert settings.estimate_cost(1_000_000, 100_000) == pytest.approx(3.0)
