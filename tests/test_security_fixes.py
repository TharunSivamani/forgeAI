"""Path escape, key forwarding, body limit, deletion, output cap and browser proxy."""

import asyncio
import sys

import pytest
from fastapi.testclient import TestClient

from app.agents.chat_loop import chat_loop
from app.core.config import settings
from app.llm.openai_provider import OpenAIProvider
from app.llm.profiles import LLMProfile, profile_store, resolve_llm_config
from app.main import app
from app.runtime.sandbox import sandbox_manager
from app.storage.paths import InvalidId, paths
from app.tools.browser.proxy import GuardProxy

client = TestClient(app)


@pytest.mark.parametrize("bad", ["..", ".", "a/b", "a\\b", "C:", "/etc", "x.", ""])
def test_ids_cannot_form_paths(bad):
    with pytest.raises(InvalidId):
        paths.user_dir(bad)
    with pytest.raises(InvalidId):
        paths.retained_artifacts_session_dir("default-user", bad)


def test_user_header_cannot_escape_storage(tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("outside")
    headers = {"X-Forge-User": tmp_path.as_posix()}
    url = "/retained-artifacts/%2E%2E/victim.txt"

    assert client.get(url, headers=headers).status_code == 400
    assert client.delete(url, headers=headers).status_code == 400
    assert victim.read_text() == "outside"
    assert not (tmp_path / "retained_artifacts").exists()


def test_saved_key_does_not_follow_a_new_url(monkeypatch):
    sent = []

    async def fake_fetch(**kwargs):
        sent.append(kwargs["api_key"])
        return [], None

    monkeypatch.setattr("app.api.routes.llm.fetch_models_detailed", fake_fetch)
    body = {"name": "bound", "provider": "openai", "api_key": "saved-key", "activate": False}
    client.post("/llm/profiles", json=body)

    ask = {"provider": "openai", "profile": "bound"}
    client.post("/llm/models", json=ask)
    client.post("/llm/models", json={**ask, "base_url": "https://elsewhere.example/v1"})
    assert sent == ["saved-key", None]

    # Editing the profile: same server keeps the key, a new server drops it.
    del body["api_key"]
    client.post("/llm/profiles", json=body)
    assert profile_store.get_profile("bound").api_key == "saved-key"
    client.post("/llm/profiles", json={**body, "base_url": "https://elsewhere.example/v1"})
    assert profile_store.get_profile("bound").api_key is None
    profile_store.delete_profile("bound")


def test_environment_key_stays_with_its_server(monkeypatch):
    monkeypatch.setattr(type(settings), "get_openai_api_key", lambda self: "env-key")
    url = "https://elsewhere.example/v1"
    profile_store.upsert_profile(LLMProfile(name="other", provider="openai", base_url=url))
    try:
        assert resolve_llm_config("other").api_key is None
        assert OpenAIProvider(base_url=url).api_key == "EMPTY"
        assert OpenAIProvider().api_key == "env-key"
    finally:
        profile_store.delete_profile("other")


def test_oversized_body_is_rejected_before_parsing():
    limit = settings.MAX_UPLOAD_BYTES + 1_000_000
    declared = client.post("/sessions/x/upload", files={"file": ("a", b"0" * (limit + 1))})
    assert declared.status_code == 413

    def chunks():
        yield b'--b\r\nContent-Disposition: form-data; name="file"; filename="a"\r\n\r\n'
        for _ in range(limit // 1_000_000 + 2):
            yield b"0" * 1_000_000

    headers = {"Content-Type": "multipart/form-data; boundary=b"}
    streamed = client.post("/sessions/x/upload", content=chunks(), headers=headers)
    assert streamed.status_code == 413


def test_cannot_delete_a_chat_while_it_replies():
    with TestClient(app) as running:
        session_id = running.post("/sessions", json={}).json()["session_id"]
        chat_loop._active.add(session_id)
        try:
            assert running.delete(f"/sessions/{session_id}").status_code == 409
            assert running.delete("/sessions").status_code == 409
        finally:
            chat_loop._active.discard(session_id)
        assert running.delete(f"/sessions/{session_id}").status_code == 200


async def test_subprocess_output_is_capped(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "SANDBOX_MAX_OUTPUT_BYTES", 1000)
    script = "print('start' + 'x' * 3_000_000 + 'end')"
    result = await sandbox_manager.execute(
        [sys.executable, "-c", script], workdir=tmp_path, backend="local"
    )
    assert result.success
    assert len(result.stdout) < 1100
    assert result.stdout.startswith("start") and result.stdout.rstrip().endswith("end")
    assert "bytes omitted" in result.stdout


async def _ask(proxy: GuardProxy, request: str) -> bytes:
    host, port = proxy.url.removeprefix("http://").split(":")
    reader, writer = await asyncio.open_connection(host, int(port))
    writer.write(f"{request}\r\n\r\n".encode())
    reply = await asyncio.wait_for(reader.read(), timeout=10)
    writer.close()
    return reply


@pytest.mark.parametrize(
    "request_line",
    [
        "GET http://127.0.0.1:1/ HTTP/1.1",
        "GET http://localhost/ HTTP/1.1",
        "GET http://[::ffff:127.0.0.1]/ HTTP/1.1",
        "CONNECT 169.254.169.254:443 HTTP/1.1",
        "CONNECT 10.0.0.1:443 HTTP/1.1",
    ],
)
async def test_browser_proxy_refuses_private_destinations(request_line):
    async with GuardProxy() as proxy:
        assert (await _ask(proxy, request_line)).startswith(b"HTTP/1.1 403")
        assert proxy.blocked
