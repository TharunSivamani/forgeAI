"""Every new chat gets a readable title: provisional first, then model-written."""

import asyncio

import pytest

from app.agents import chat_loop as module
from app.agents.chat_loop import clean_title
from app.llm.base import LLMResponse
from app.storage.db import storage


def _llm(monkeypatch, title):
    async def chat(messages, **_):
        return LLMResponse(content="Sure, here is the answer.")

    async def complete(*_, **__):
        if isinstance(title, Exception):
            raise title
        if callable(title):
            return await title()
        return title

    monkeypatch.setattr(module.llm_router, "chat", chat)
    monkeypatch.setattr(module.llm_router, "complete", complete)


def _session(title: str | None = None) -> tuple[str, str]:
    user = storage.create_user(name="t", role="owner")
    kwargs = {"title": title} if title else {}
    return user["user_id"], storage.create_session(user["user_id"], **kwargs)["session_id"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Fixing the login bug", "Fixing the login bug"),
        ('"Fixing the login bug."', "Fixing the login bug"),
        ("Title: Fixing the login bug", "Fixing the login bug"),
        ("**Fixing the login bug**", "Fixing the login bug"),
        ("# Fixing the login bug\nSome extra explanation", "Fixing the login bug"),
        ("\n\n  Fixing   the\tlogin bug!  ", "Fixing the login bug"),
        ("", "fallback"),
        ('""', "fallback"),
    ],
)
def test_clean_title(raw, expected):
    assert clean_title(raw, "fallback") == expected


def test_clean_title_cuts_long_text_at_a_word():
    title = clean_title("word " * 40, "x", max_chars=20)
    assert len(title) <= 20
    assert not title.endswith(" ")
    assert title == "word word word word"


async def test_new_chat_gets_a_model_written_title(monkeypatch):
    _llm(monkeypatch, '"Fixing the login bug."')
    user_id, session_id = _session()
    await module.chat_loop.run(user_id=user_id, session_id=session_id, content="login is broken")
    assert storage.get_session(session_id)["title"] == "Fixing the login bug"


async def test_title_is_set_from_the_first_message_even_if_the_model_fails(monkeypatch):
    _llm(monkeypatch, RuntimeError("down"))
    user_id, session_id = _session()
    await module.chat_loop.run(
        user_id=user_id, session_id=session_id, content="How do I reset my password?"
    )
    assert storage.get_session(session_id)["title"] == "How do I reset my password"


async def test_slow_title_does_not_hold_up_the_reply(monkeypatch):
    async def slow():
        await asyncio.sleep(5)
        return "Too late"

    monkeypatch.setattr(module, "_TITLE_TIMEOUT_SECONDS", 0.05)
    _llm(monkeypatch, slow)
    user_id, session_id = _session()
    result = await module.chat_loop.run(user_id=user_id, session_id=session_id, content="hello")
    assert result["content"]
    assert storage.get_session(session_id)["title"] == "hello"


async def test_existing_custom_title_is_kept(monkeypatch):
    _llm(monkeypatch, "Something else")
    user_id, session_id = _session("My project notes")
    await module.chat_loop.run(user_id=user_id, session_id=session_id, content="hello")
    assert storage.get_session(session_id)["title"] == "My project notes"


async def test_only_the_first_turn_is_titled(monkeypatch):
    _llm(monkeypatch, "First title")
    user_id, session_id = _session()
    await module.chat_loop.run(user_id=user_id, session_id=session_id, content="one")
    _llm(monkeypatch, "Second title")
    await module.chat_loop.run(user_id=user_id, session_id=session_id, content="two")
    assert storage.get_session(session_id)["title"] == "First title"
