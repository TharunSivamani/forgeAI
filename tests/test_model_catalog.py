"""Model list: metadata, caching, per-chat model, and the default project folder."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from starlette.requests import Request

from app.agents import chat_loop as chat_module
from app.api import deps
from app.api.routes import llm as llm_routes
from app.api.routes import sessions as session_routes
from app.core.config import settings
from app.llm import catalog as catalog_module
from app.llm.base import LLMResponse
from app.llm.catalog import ModelCatalog, parse_model_item
from app.llm.profiles import ResolvedLLMConfig
from app.main import app
from app.storage.db import storage

client = TestClient(app)

DIAL_CHAT = {
    "id": "gpt-6-luna-2026-09-22",
    "display_name": "GPT-6 Luna",
    "owner": "OpenAI",
    "features": {"tools": True, "chat_completion": True},
    "capabilities": {"chat_completion": True, "embeddings": False},
    "limits": {"max_prompt_tokens": 200000},
    "deprecation_date": "2027-01-01",
}


# ---- metadata -----------------------------------------------------------------


def test_parse_rich_item():
    info = parse_model_item(DIAL_CHAT)
    assert (info.id, info.name, info.owner, info.kind) == (
        "gpt-6-luna-2026-09-22",
        "GPT-6 Luna",
        "OpenAI",
        "chat",
    )
    assert info.context_window == 200000
    assert info.supports_tools is True
    assert info.deprecation_date == "2027-01-01"


@pytest.mark.parametrize(
    ("item", "kind"),
    [
        ({"id": "text-embedding-3-small-1", "capabilities": {"embeddings": True}}, "embedding"),
        ({"id": "text-embedding-ada-002"}, "embedding"),
        ({"id": "whisper-001", "capabilities": {"chat_completion": True}}, "audio"),
        ({"id": "tts-hd-001"}, "audio"),
        ({"id": "gpt-image-2-2026-04-21"}, "image"),
        ({"id": "veo-3.1-generate-001"}, "image"),
        ({"id": "gpt-4o"}, "chat"),
    ],
)
def test_kind_is_not_taken_from_chat_completion_flag(item, kind):
    assert parse_model_item(item).kind == kind


def test_plain_openai_item_has_unknowns_not_guesses():
    info = parse_model_item({"id": "gpt-4o"})
    assert info.supports_tools is None
    assert info.context_window is None
    assert info.name == "gpt-4o"


# ---- cache --------------------------------------------------------------------


class FakeFetch:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = 0

    async def __call__(self, **_):
        self.calls += 1
        await asyncio.sleep(0)
        result = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        return result


GOOD = ([{"id": "b-model"}, {"id": "A-model"}], None)


@pytest.fixture
def clock(monkeypatch):
    now = {"t": 1000.0}
    monkeypatch.setattr(catalog_module, "_now", lambda: now["t"])
    return now


async def test_second_call_is_served_from_cache(monkeypatch, clock):
    fetch = FakeFetch(GOOD)
    monkeypatch.setattr(catalog_module, "fetch_model_items", fetch)
    cat = ModelCatalog()
    first = await cat.get("azure", "https://x", "k")
    second = await cat.get("azure", "https://x", "k")
    assert fetch.calls == 1
    assert [m.id for m in first.models] == ["A-model", "b-model"]
    assert second.fetched_at == first.fetched_at and not second.stale


async def test_expired_list_is_served_at_once_and_refreshed_in_background(monkeypatch, clock):
    fetch = FakeFetch(GOOD, ([{"id": "new-model"}], None))
    monkeypatch.setattr(catalog_module, "fetch_model_items", fetch)
    cat = ModelCatalog()
    await cat.get("azure", "https://x", "k")
    clock["t"] += settings.MODEL_LIST_TTL_SECONDS + 1
    stale = await cat.get("azure", "https://x", "k")
    assert [m.id for m in stale.models] == ["A-model", "b-model"]
    await asyncio.sleep(0.01)
    fresh = await cat.get("azure", "https://x", "k")
    assert [m.id for m in fresh.models] == ["new-model"]
    assert fetch.calls == 2


async def test_refresh_flag_refetches(monkeypatch, clock):
    fetch = FakeFetch(GOOD)
    monkeypatch.setattr(catalog_module, "fetch_model_items", fetch)
    cat = ModelCatalog()
    await cat.get("azure", "https://x", "k")
    await cat.get("azure", "https://x", "k", refresh=True)
    assert fetch.calls == 2


async def test_failed_refresh_keeps_last_good_list(monkeypatch, clock):
    fetch = FakeFetch(GOOD, ([], "HTTP 500: down"))
    monkeypatch.setattr(catalog_module, "fetch_model_items", fetch)
    cat = ModelCatalog()
    await cat.get("azure", "https://x", "k")
    result = await cat.get("azure", "https://x", "k", refresh=True)
    assert [m.id for m in result.models] == ["A-model", "b-model"]
    assert result.stale is True
    assert result.error == "HTTP 500: down"


async def test_first_fetch_failure_reports_error_and_retries_soon(monkeypatch, clock):
    fetch = FakeFetch(([], "HTTP 401: no key"), GOOD)
    monkeypatch.setattr(catalog_module, "fetch_model_items", fetch)
    cat = ModelCatalog()
    failed = await cat.get("azure", "https://x", None)
    assert failed.models == [] and failed.error == "HTTP 401: no key"
    # Within the retry window the failure is not re-fetched.
    await cat.get("azure", "https://x", None)
    assert fetch.calls == 1
    clock["t"] += catalog_module.ERROR_RETRY_SECONDS + 1
    recovered = await cat.get("azure", "https://x", None)
    assert [m.id for m in recovered.models] == ["A-model", "b-model"]
    assert recovered.error is None


async def test_concurrent_requests_share_one_fetch(monkeypatch, clock):
    fetch = FakeFetch(GOOD)
    monkeypatch.setattr(catalog_module, "fetch_model_items", fetch)
    cat = ModelCatalog()
    await asyncio.gather(*(cat.get("azure", "https://x", "k") for _ in range(5)))
    assert fetch.calls == 1


async def test_lists_are_kept_per_key_and_server(monkeypatch, clock):
    fetch = FakeFetch(GOOD)
    monkeypatch.setattr(catalog_module, "fetch_model_items", fetch)
    cat = ModelCatalog()
    await cat.get("azure", "https://x", "key-1")
    await cat.get("azure", "https://x", "key-2")
    await cat.get("azure", "https://y", "key-1")
    assert fetch.calls == 3
    assert cat.peek("azure", "https://x", "key-1") == ["A-model", "b-model"]
    assert cat.peek("azure", "https://x", "other") is None


# ---- routes -------------------------------------------------------------------


@pytest.fixture
def azure_profile(monkeypatch):
    def resolved(name=None):
        return ResolvedLLMConfig(
            provider="azure",
            model="gpt-6-luna-2026-09-22",
            api_key="k",
            base_url="https://x",
            profile_name="p",
        )

    cat = ModelCatalog()
    for module in (llm_routes, session_routes):
        monkeypatch.setattr(module, "resolve_llm_config", resolved)
        monkeypatch.setattr(module, "model_catalog", cat)
    monkeypatch.setattr(
        catalog_module, "fetch_model_items", FakeFetch(([DIAL_CHAT, {"id": "whisper-001"}], None))
    )
    return cat


def test_models_route_returns_details_and_freshness(azure_profile):
    body = client.get("/llm/models").json()
    assert body["current_model"] == "gpt-6-luna-2026-09-22"
    assert body["count"] == 2 and body["stale"] is False and body["error"] is None
    luna = next(m for m in body["models"] if m["id"] == "gpt-6-luna-2026-09-22")
    assert luna["context_window"] == 200000 and luna["supports_tools"] is True
    assert next(m for m in body["models"] if m["id"] == "whisper-001")["kind"] == "audio"
    assert body["fetched_at"]


def test_current_model_matches_the_list_ids(monkeypatch, azure_profile):
    monkeypatch.setattr(
        llm_routes,
        "resolve_llm_config",
        lambda name=None: ResolvedLLMConfig(
            provider="azure",
            model="azure/gpt-6-luna-2026-09-22",
            api_key="k",
            base_url="https://x",
            profile_name="p",
        ),
    )
    assert client.get("/llm/models").json()["current_model"] == "gpt-6-luna-2026-09-22"


def test_models_route_unknown_profile_is_404(azure_profile):
    assert client.get("/llm/models", params={"profile": "nope"}).status_code == 404


def test_adhoc_model_fetch_uses_the_env_key_when_blank(monkeypatch):
    seen = {}

    async def fake(**kwargs):
        seen.update(kwargs)
        return ["m"], None

    monkeypatch.setattr(llm_routes, "fetch_models_detailed", fake)
    monkeypatch.setattr(settings, "AZURE_API_BASE", "https://azure.example")
    monkeypatch.setattr(settings, "AZURE_API_KEY", SecretStr("env-key"))
    response = client.post(
        "/llm/models", json={"provider": "azure", "base_url": "https://azure.example"}
    )
    assert response.json()["models"] == ["m"]
    assert seen["api_key"] == "env-key"
    # ...but never sent to some other server.
    client.post("/llm/models", json={"provider": "azure", "base_url": "https://evil.example"})
    assert seen["api_key"] is None


# ---- per-chat model -----------------------------------------------------------


def _new_session() -> str:
    return storage.create_session(settings.DEFAULT_USER_ID)["session_id"]


def test_patch_renames_and_pins_model_then_clears(monkeypatch):
    monkeypatch.setattr(deps.settings, "ALLOW_DEV_IDENTITY", False)
    sid = _new_session()
    body = client.patch(
        f"/sessions/{sid}", json={"title": '"Fixing login."', "model": "gpt-4o"}
    ).json()
    assert body == {"session_id": sid, "title": "Fixing login", "model_override": "gpt-4o"}
    assert client.get(f"/sessions/{sid}").json()["model_override"] == "gpt-4o"
    cleared = client.patch(f"/sessions/{sid}", json={"model": ""}).json()
    assert cleared["model_override"] is None
    assert cleared["title"] == "Fixing login"


def test_patch_rejects_unknown_model_when_a_list_is_cached(monkeypatch, azure_profile):
    client.get("/llm/models")  # fills the cache
    sid = _new_session()
    assert client.patch(f"/sessions/{sid}", json={"model": "zzz"}).status_code == 400
    assert client.patch(f"/sessions/{sid}", json={"model": "whisper-001"}).status_code == 200
    assert client.patch(f"/sessions/{sid}", json={"title": "  "}).status_code == 400


def test_patch_for_someone_elses_chat_is_404():
    assert client.patch("/sessions/does-not-exist", json={"model": "x"}).status_code == 404


async def test_chat_uses_the_chats_own_model(monkeypatch):
    seen = []

    async def chat(messages, *, model=None, **_):
        seen.append(model)
        return LLMResponse(content="ok")

    async def complete(*_, **__):
        return "title"

    monkeypatch.setattr(chat_module.llm_router, "chat", chat)
    monkeypatch.setattr(chat_module.llm_router, "complete", complete)
    user = storage.create_user(name="t", role="owner")
    pinned = storage.create_session(user["user_id"])["session_id"]
    plain = storage.create_session(user["user_id"])["session_id"]
    storage.set_session_model(pinned, user["user_id"], "gpt-4o")
    await chat_module.chat_loop.run(user_id=user["user_id"], session_id=pinned, content="hi")
    await chat_module.chat_loop.run(user_id=user["user_id"], session_id=plain, content="hi")
    assert seen == ["gpt-4o", None]
    # The reply is labelled with the model that actually answered.
    labelled = [
        m["metadata"]["model"]
        for sid in (pinned, plain)
        for m in storage.list_messages(sid)
        if m["role"] == "assistant"
    ]
    assert labelled[0] == "gpt-4o"
    assert labelled[1] != "gpt-4o"


def _serve_models(monkeypatch, *ids):
    """Make the active profile appear to offer exactly these models."""
    monkeypatch.setattr(
        chat_module.model_catalog, "peek", lambda *args, **kwargs: list(ids) if ids else None
    )


def test_pinned_model_is_used_when_the_profile_offers_it(monkeypatch):
    _serve_models(monkeypatch, "gpt-4o", "other")
    user = storage.create_user(name="t", role="owner")
    sid = storage.create_session(user["user_id"])["session_id"]
    storage.set_session_model(sid, user["user_id"], "gpt-4o")
    assert chat_module.chat_loop._chat_model(storage.get_session(sid)) == "gpt-4o"


def test_pinned_model_is_ignored_when_the_profile_does_not_offer_it(monkeypatch):
    _serve_models(monkeypatch, "llama3", "qwen3")
    user = storage.create_user(name="t", role="owner")
    sid = storage.create_session(user["user_id"])["session_id"]
    storage.set_session_model(sid, user["user_id"], "gpt-4o")
    assert chat_module.chat_loop._chat_model(storage.get_session(sid)) is None
    # The pin is kept, so switching the profile back restores it.
    assert storage.get_session(sid)["model_override"] == "gpt-4o"


def test_pinned_model_is_trusted_when_no_list_is_cached(monkeypatch):
    _serve_models(monkeypatch)
    user = storage.create_user(name="t", role="owner")
    sid = storage.create_session(user["user_id"])["session_id"]
    storage.set_session_model(sid, user["user_id"], "gpt-4o")
    assert chat_module.chat_loop._chat_model(storage.get_session(sid)) == "gpt-4o"
    assert chat_module.chat_loop._chat_model(None) is None


# ---- default project folder ---------------------------------------------------


def _request(client_host="127.0.0.1", headers=()):
    return Request(
        {
            "type": "http",
            "client": (client_host, 5555),
            "headers": [(k.encode(), v.encode()) for k, v in headers],
        }
    )


@pytest.fixture
def launch(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "DEFAULT_PROJECT_ROOT", None)
    monkeypatch.setattr(settings, "LAUNCH_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "HOST", "127.0.0.1")
    return str(tmp_path.resolve())


def test_default_folder_is_where_ui_was_launched(launch):
    assert deps.default_project_root(_request()) == launch
    assert deps.default_project_root(_request("::1")) == launch


def test_default_folder_not_offered_to_remote_or_proxied_callers(launch):
    assert deps.default_project_root(_request("203.0.113.9")) is None
    assert deps.default_project_root(_request(headers=[("x-forwarded-for", "1.2.3.4")])) is None


def test_default_folder_not_offered_when_server_is_not_on_loopback(launch, monkeypatch):
    monkeypatch.setattr(settings, "HOST", "0.0.0.0")
    assert deps.default_project_root(_request()) is None


def test_explicit_default_root_always_applies(launch, monkeypatch, tmp_path):
    chosen = tmp_path / "chosen"
    chosen.mkdir()
    monkeypatch.setattr(settings, "DEFAULT_PROJECT_ROOT", str(chosen))
    monkeypatch.setattr(settings, "HOST", "0.0.0.0")
    assert deps.default_project_root(_request("203.0.113.9")) == str(chosen.resolve())


def test_missing_default_folder_is_ignored(launch, monkeypatch):
    monkeypatch.setattr(settings, "LAUNCH_DIR", "/definitely/not/here")
    assert deps.default_project_root(_request()) is None


def test_new_chat_opens_in_the_default_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "DEFAULT_PROJECT_ROOT", str(tmp_path))
    created = client.post("/sessions", json={}).json()
    assert created["project_root"] == str(tmp_path.resolve())
    own = tmp_path / "own"
    own.mkdir()
    named = client.post("/sessions", json={"project_root": str(own)}).json()
    assert named["project_root"] == str(own.resolve())
    assert client.get("/system/defaults").json() == {"project_root": str(tmp_path.resolve())}
