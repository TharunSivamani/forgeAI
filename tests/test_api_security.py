"""Upload, user-management, API-key and browser URL checks."""

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import settings
from app.llm.base import LLMResponse
from app.llm.router import llm_router
from app.main import app
from app.storage.db import storage
from app.storage.paths import paths
from app.tools.browser.tool import check_url
from app.tools.calculator.tool import CalculatorTool
from app.tools.registry import ToolRegistry

client = TestClient(app)


def _upload(session_id: str, name: str, data: bytes = b"x"):
    return client.post(f"/sessions/{session_id}/upload", files={"file": (name, data)})


def _session() -> str:
    return storage.create_session(settings.DEFAULT_USER_ID)["session_id"]


@pytest.mark.parametrize("name", ["../../evil.txt", r"..\..\evil.txt", "/tmp/evil.txt"])
def test_upload_name_cannot_escape(name):
    session_id = _session()
    response = _upload(session_id, name)
    assert response.json()["filename"] == "evil.txt"
    uploads = paths.uploads_path(settings.DEFAULT_USER_ID, session_id)
    assert (uploads / "evil.txt").is_file()


def test_upload_does_not_overwrite():
    session_id = _session()
    assert _upload(session_id, "a.txt").json()["filename"] == "a.txt"
    assert _upload(session_id, "a.txt").json()["filename"] == "a-1.txt"


def test_upload_size_limit(monkeypatch):
    monkeypatch.setattr(settings, "MAX_UPLOAD_BYTES", 4)
    assert _upload(_session(), "big.bin", b"12345").status_code == 413


def test_only_owner_can_create_users(monkeypatch):
    monkeypatch.setattr(settings, "ALLOW_DEV_IDENTITY", True)
    viewer = storage.create_user(name="v", role="viewer")
    response = client.post(
        "/users",
        json={"name": "x", "role": "owner"},
        headers={"X-Forge-User": viewer["user_id"]},
    )
    assert response.status_code == 403


def test_api_key(monkeypatch):
    monkeypatch.setattr(settings, "API_KEY", SecretStr("k"))
    assert client.get("/health").status_code == 401
    assert client.get("/health", headers={"X-API-Key": "k"}).status_code == 200
    # Keys never go in URLs; the browser gets a cookie instead.
    assert client.get("/health?api_key=k").status_code == 401
    browser = TestClient(app)
    login = browser.post("/auth/session", headers={"X-API-Key": "k"})
    assert "HttpOnly" in login.headers["set-cookie"]
    assert "k;" not in login.headers["set-cookie"]
    assert browser.get("/health").status_code == 200
    assert browser.post("/users", json={"name": "x"}).status_code == 401


@pytest.mark.parametrize(
    "url",
    ["file:///etc/passwd", "http://127.0.0.1:8000", "http://169.254.169.254/", "http://[::1]/"],
)
async def test_browser_blocks_internal_urls(url):
    with pytest.raises(ValueError):
        await check_url(url)


def test_chat_turn_end_to_end(monkeypatch, tmp_path):
    """HTTP request -> LLM -> real write_file tool -> final answer -> stored history."""
    responses = [
        LLMResponse(
            content=None,
            tool_calls=[
                {"id": "c1", "name": "write_file", "arguments": {"path": "o.txt", "content": "hi"}}
            ],
        ),
        LLMResponse(content="written"),
    ]

    async def chat(*_, **__):
        return responses.pop(0)

    async def complete(*_, **__):
        return "title"

    monkeypatch.setattr(llm_router, "chat", chat)
    monkeypatch.setattr(llm_router, "complete", complete)
    session_id = client.post("/sessions", json={"project_root": str(tmp_path)}).json()["session_id"]

    body = client.post(f"/sessions/{session_id}/chat", json={"content": "write it"}).json()

    assert body["content"] == "written"
    assert (tmp_path / "o.txt").read_text() == "hi"
    assert [m["role"] for m in body["messages"]] == ["user", "assistant", "tool", "assistant"]
    assert client.get(f"/sessions/{session_id}").json()["title"] == "title"


def test_other_users_session_is_not_found(monkeypatch):
    monkeypatch.setattr(settings, "ALLOW_DEV_IDENTITY", True)
    session_id = _session()
    other = storage.create_user(name="o", role="member")["user_id"]
    for path in ("", "/messages", "/files", "/stats", "/project", "/stream"):
        response = client.get(f"/sessions/{session_id}{path}", headers={"X-Forge-User": other})
        assert response.status_code == 404, path


def test_duplicate_tool_name_is_rejected():
    registry = ToolRegistry()
    registry.register(CalculatorTool())
    with pytest.raises(ValueError):
        registry.register(CalculatorTool())
