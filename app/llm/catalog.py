"""Cached, annotated model lists per provider endpoint.

The web UI reads from here instead of calling the provider on every page load:
a list is fetched once, served from memory, refreshed in the background after
`MODEL_LIST_TTL_SECONDS`, and the last good list is kept when a refresh fails.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any

from app.core.config import settings
from app.core.logger import logger
from app.llm.profiles import (
    context_window_from_item,
    default_base_url,
    fetch_model_items,
    resolve_llm_config,
)


def _now() -> float:
    """The catalog's clock; a function so tests can move it without touching asyncio's."""
    return time.monotonic()


# Name fragments of models that are not chat models, for providers that do not say.
_AUDIO = ("whisper", "tts", "transcribe", "speech")
_IMAGE = ("image", "dall-e", "stable-image", "sd3", "veo", "imagen")
# After a failed fetch, try again after this long rather than waiting out the full TTL.
ERROR_RETRY_SECONDS = 30
_EMBEDDING = ("embedding", "embed-")


@dataclass
class ModelInfo:
    id: str
    name: str
    owner: str | None = None
    # chat | embedding | audio | image
    kind: str = "chat"
    context_window: int | None = None
    # None means the provider does not say.
    supports_tools: bool | None = None
    deprecation_date: str | None = None


def _kind(item: dict[str, Any]) -> str:
    model_id = str(item.get("id", "")).lower()
    capabilities = item.get("capabilities")
    if isinstance(capabilities, dict) and capabilities.get("embeddings"):
        return "embedding"
    if any(part in model_id for part in _EMBEDDING):
        return "embedding"
    if any(part in model_id for part in _AUDIO):
        return "audio"
    if any(part in model_id for part in _IMAGE):
        return "image"
    return "chat"


def parse_model_item(item: dict[str, Any]) -> ModelInfo:
    features = item.get("features")
    tools = features.get("tools") if isinstance(features, dict) else None
    deprecation = item.get("deprecation_date")
    return ModelInfo(
        id=str(item["id"]),
        name=str(item.get("display_name") or item["id"]),
        owner=str(item["owner"]) if item.get("owner") else None,
        kind=_kind(item),
        context_window=context_window_from_item(item),
        supports_tools=tools if isinstance(tools, bool) else None,
        deprecation_date=str(deprecation) if deprecation else None,
    )


@dataclass
class CatalogResult:
    provider: str
    base_url: str | None
    models: list[ModelInfo]
    fetched_at: str | None
    # True when this is an older list because the latest refresh failed.
    stale: bool = False
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["count"] = len(self.models)
        return data


@dataclass
class _Entry:
    models: list[ModelInfo]
    fetched_at: float
    fetched_iso: str
    error: str | None = None


def _key(provider: str, base_url: str | None, api_key: str | None) -> tuple[str, str, str]:
    # The key is part of the identity (it can change what is listed) but is only held hashed.
    digest = hashlib.sha256((api_key or "").encode()).hexdigest()[:12]
    return provider.lower(), (base_url or "").rstrip("/"), digest


class ModelCatalog:
    def __init__(self) -> None:
        self._entries: dict[tuple[str, str, str], _Entry] = {}
        self._inflight: dict[tuple[str, str, str], asyncio.Task[_Entry | None]] = {}

    async def _fetch(
        self, key: tuple[str, str, str], provider: str, base_url: str | None, api_key: str | None
    ) -> _Entry | None:
        """Fetch and store. On failure keep the last good list and record the reason."""
        items, error = await fetch_model_items(
            provider=provider, base_url=base_url, api_key=api_key
        )
        previous = self._entries.get(key)
        if error:
            logger.info("Model list for %s failed: %s", provider, error)
            if previous:
                # Keep serving the last good list, and wait a while before trying again.
                previous.error = error
                previous.fetched_at = _now()
            else:
                self._entries[key] = _Entry([], _now(), "", error)
            return self._entries[key]
        models = sorted((parse_model_item(item) for item in items), key=lambda m: m.id.lower())
        entry = _Entry(
            models=models,
            fetched_at=_now(),
            fetched_iso=datetime.now(UTC).isoformat(),
        )
        self._entries[key] = entry
        return entry

    def _start(
        self, key: tuple[str, str, str], provider: str, base_url: str | None, api_key: str | None
    ) -> asyncio.Task[_Entry | None]:
        task = self._inflight.get(key)
        if task is None or task.done():
            task = asyncio.create_task(self._fetch(key, provider, base_url, api_key))
            self._inflight[key] = task
            task.add_done_callback(lambda _t, k=key: self._inflight.pop(k, None))
        return task

    async def get(
        self,
        provider: str,
        base_url: str | None,
        api_key: str | None,
        *,
        refresh: bool = False,
    ) -> CatalogResult:
        provider = provider.lower().strip()
        base_url = (base_url or default_base_url(provider) or "").rstrip("/") or None
        key = _key(provider, base_url, api_key)
        entry = self._entries.get(key)

        if entry is None or refresh:
            await self._start(key, provider, base_url, api_key)
            entry = self._entries.get(key)
        else:
            limit = ERROR_RETRY_SECONDS if entry.error else settings.MODEL_LIST_TTL_SECONDS
            if _now() - entry.fetched_at > limit:
                task = self._start(key, provider, base_url, api_key)
                if not entry.models:
                    # Nothing to serve meanwhile, so wait for the retry.
                    await task
                    entry = self._entries.get(key)

        assert entry is not None
        return CatalogResult(
            provider=provider,
            base_url=base_url,
            models=list(entry.models),
            fetched_at=entry.fetched_iso or None,
            stale=bool(entry.error and entry.models),
            error=entry.error,
        )

    def peek(self, provider: str, base_url: str | None, api_key: str | None) -> list[str] | None:
        """Cached model ids without any network call, or None when nothing is cached."""
        provider = provider.lower().strip()
        base_url = (base_url or default_base_url(provider) or "").rstrip("/") or None
        entry = self._entries.get(_key(provider, base_url, api_key))
        return [m.id for m in entry.models] if entry and entry.models else None

    async def warm(self, profile: str | None = None) -> None:
        """Load the active profile's list in the background at startup."""
        try:
            resolved = resolve_llm_config(profile)
            await self.get(resolved.provider, resolved.base_url, resolved.api_key)
        except Exception as exc:  # noqa: BLE001
            logger.info("Model list warm-up skipped: %s", exc)

    def clear(self) -> None:
        self._entries.clear()


model_catalog = ModelCatalog()
