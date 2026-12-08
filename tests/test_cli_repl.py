from app.cli import repl
from app.cli.repl import ReplState, format_exit_summary, last_resumable_session, token_bar


def _state() -> ReplState:
    return ReplState(user_id="u", session_id="empty", project_root="/p")


def test_exit_summary_includes_resume_command():
    lines = format_exit_summary(
        title="My chat", session_id="abc123", tokens=3120, limit=128_000, elapsed=65
    )
    text = "\n".join(lines)
    assert "My chat" in text
    assert "3.12k/128k" in text
    assert "forgeai chat --session abc123" in text
    assert "forgeai chat -c" in text


def test_token_bar_is_bounded():
    assert token_bar(0, 0) == "[............] 0%"
    assert token_bar(10**9, 100).endswith("100%")


def test_resumable_session_is_the_chat_this_run_used(monkeypatch):
    monkeypatch.setattr(repl.storage, "get_session", lambda sid: {"session_id": sid})
    state = _state()
    state.chatted_session = "used"
    assert last_resumable_session(state) == {"session_id": "used"}


def test_resumable_session_none_when_nothing_was_sent():
    assert last_resumable_session(_state()) is None


def test_context_window_from_item_handles_known_shapes():
    from app.llm.profiles import context_window_from_item as parse

    assert parse({"limits": {"max_total_tokens": 128000}}) == 128000
    assert parse({"limits": {"max_prompt_tokens": 200000, "max_completion_tokens": 9}}) == 200000
    assert parse({"max_model_len": 32768}) == 32768
    assert parse({"context_length": 8192}) == 8192
    assert parse({"id": "gpt-4o"}) is None
    assert parse({"limits": {"max_total_tokens": True}}) is None


def test_argument_completion_suggests_models_and_profiles(monkeypatch):
    from prompt_toolkit.document import Document

    state = _state()
    state.models = ["gpt-4o", "gpt-6-luna", "llama3"]
    monkeypatch.setattr(repl.profile_store, "list_profiles", lambda: [])
    completer = repl._make_completer(state)

    def names(text: str) -> list[str]:
        return [c.text for c in completer.get_completions(Document(text), None)]

    assert names("/model lun") == ["gpt-6-luna"]
    assert names("/profile ") == ["new"]
    assert names("/prof") == ["/profile"]
    assert names("/model gpt-4o extra") == []


def test_context_tokens_is_latest_call_not_the_running_total():
    from app.storage.db import storage

    user = storage.ensure_default_user()
    sid = storage.create_session(user["user_id"])["session_id"]
    for prompt, completion in [(1000, 50), (1200, 80), (1500, 100)]:
        storage.record_tokens(
            user_id=user["user_id"],
            session_id=sid,
            prompt_tokens=prompt,
            completion_tokens=completion,
        )
    stats = storage.session_stats(sid)
    assert stats["total_tokens"] == 3930
    assert stats["context_tokens"] == 1600


def test_context_tokens_is_zero_without_calls():
    from app.storage.db import storage

    user = storage.ensure_default_user()
    sid = storage.create_session(user["user_id"])["session_id"]
    assert storage.session_stats(sid)["context_tokens"] == 0


async def test_search_with_no_results_is_a_failure(monkeypatch):
    from app.tools.search.tool import SearchTool

    async def empty(self, query, max_results):  # noqa: ANN001, ARG001
        return []

    monkeypatch.setattr(SearchTool, "_search_duckduckgo", empty)
    result = await SearchTool().execute("anything")
    assert result.success is False
    assert "No search results" in (result.error or "")


MODELS = ["gpt-4o", "gpt-6-luna-2026-09-22", "gpt-6-sol-2026-09-22", "claude-sonnet-5-5@default"]


def test_resolve_model_choice_exact_and_unique_partial():
    from app.cli.repl import resolve_model_choice

    assert resolve_model_choice("gpt-4o", MODELS) == ("gpt-4o", [])
    assert resolve_model_choice("azure/gpt-4o", MODELS) == ("gpt-4o", [])
    assert resolve_model_choice("GPT-4O", MODELS) == ("gpt-4o", [])
    assert resolve_model_choice("gpt-6-luna", MODELS) == ("gpt-6-luna-2026-09-22", [])
    assert resolve_model_choice("sonnet", MODELS) == ("claude-sonnet-5-5@default", [])


def test_resolve_model_choice_rejects_unknown_and_ambiguous():
    from app.cli.repl import resolve_model_choice

    chosen, suggestions = resolve_model_choice("gpt-6", MODELS)
    assert chosen is None
    assert suggestions == ["gpt-6-luna-2026-09-22", "gpt-6-sol-2026-09-22"]
    assert resolve_model_choice("zzz", MODELS) == (None, [])
    chosen, suggestions = resolve_model_choice("gpt-4", MODELS)
    assert chosen == "gpt-4o"


async def test_model_command_does_not_save_unknown_name(monkeypatch, capsys):
    from app.llm.profiles import LLMProfile

    saved: list[LLMProfile] = []
    profile = LLMProfile(name="p", provider="openai", base_url="http://x", model="gpt-4o")
    monkeypatch.setattr(repl.profile_store, "resolve_profile", lambda name: profile)
    monkeypatch.setattr(repl.profile_store, "upsert_profile", lambda p, **k: saved.append(p))
    state = _state()
    state.models = MODELS
    await repl.cmd_model_use(state, "zzz")
    assert saved == []
    assert profile.model == "gpt-4o"
    assert "no model named" in capsys.readouterr().out


def test_env_api_key_only_for_the_providers_own_server(monkeypatch):
    from pydantic import SecretStr

    from app.core.config import settings
    from app.llm.profiles import env_api_key

    monkeypatch.setattr(settings, "AZURE_API_KEY", SecretStr("az"))
    monkeypatch.setattr(settings, "AZURE_API_BASE", "https://azure.example")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", SecretStr("oa"))
    assert env_api_key("azure", "https://azure.example") == "az"
    assert env_api_key("azure", "https://elsewhere.example") is None
    assert env_api_key("openai", "https://api.openai.com/v1") == "oa"
    assert env_api_key("openai", "https://evil.example/v1") is None


def _record_call(state, call_id="c1", **finished):
    repl.record_tool_event(
        state, "ToolStarted", {"call_id": call_id, "tool": "search", "arguments": {"query": "q"}}
    )
    if finished:
        repl.record_tool_event(state, "ToolFinished", {"call_id": call_id, **finished})


def test_tool_log_keeps_full_output_and_pairs_by_call_id():
    state = _state()
    _record_call(state, "a", success=True, output="x" * 500)
    _record_call(state, "b", success=False, error="boom")
    assert [e["call_id"] for e in state.tool_log] == ["a", "b"]
    assert state.tool_log[0]["output"] == "x" * 500
    assert state.tool_log[1]["error"] == "boom"


def test_tool_log_is_capped():
    state = _state()
    for i in range(repl.TOOL_LOG_LIMIT + 10):
        _record_call(state, str(i), success=True, output="o")
    assert len(state.tool_log) == repl.TOOL_LOG_LIMIT
    assert state.tool_log[-1]["call_id"] == str(repl.TOOL_LOG_LIMIT + 9)


def test_format_tool_call_shows_everything_and_caps_long_output():
    state = _state()
    _record_call(state, success=True, output="\n".join(f"line {i}" for i in range(500)))
    lines = repl.format_tool_call(state.tool_log[-1], max_lines=20)
    assert lines[0] == "search  (ok)"
    assert '"query": "q"' in "\n".join(lines)
    assert len(lines) == 21
    assert "more lines" in lines[-1]


def test_format_tool_call_marks_unfinished_and_failed():
    state = _state()
    _record_call(state)
    assert "running or interrupted" in repl.format_tool_call(state.tool_log[-1])[0]
    _record_call(state, "d", success=False, error="line1\nline2")
    text = "\n".join(repl.format_tool_call(state.tool_log[-1]))
    assert "(failed)" in text and "line2" in text


def test_last_command_handles_empty_and_out_of_range(capsys):
    state = _state()
    repl.cmd_last(state, "")
    assert "no tool calls" in capsys.readouterr().out
    _record_call(state, success=True, output="ok")
    repl.cmd_last(state, "5")
    assert "only 1 tool call" in capsys.readouterr().out
    repl.cmd_last(state, "x")
    assert "usage" in capsys.readouterr().out


def test_error_preview_gets_more_room_than_output():
    from app.cli.render import summarize_result

    long = "e" * 150
    assert len(summarize_result({"error": long})) == 150
    assert summarize_result({"output": long}).endswith("…")


def test_turn_footer_shows_duration_and_clock_time():
    from datetime import datetime

    from app.cli.repl import format_turn_footer

    assert format_turn_footer(4.2, datetime(2026, 12, 8, 12, 20)) == "Done in 4s · 12:20 PM"
    assert format_turn_footer(75, datetime(2026, 12, 8, 9, 5)) == "Done in 1m15s · 9:05 AM"
    stopped = format_turn_footer(3, datetime(2026, 12, 8, 23, 59), cancelled=True)
    assert stopped == "Stopped after 3s · 11:59 PM"
