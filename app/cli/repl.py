from __future__ import annotations

import asyncio
import contextlib
import difflib
import html
import io
import json
import logging
import re
import shutil
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from app.cli import render
from app.cli.banner import ensure_utf8_stdio, print_welcome_panel, thin_rule
from app.cli.render import TurnPrinter
from app.cli.select import Choice, select_option
from app.core.config import settings
from app.core.logger import console_handler
from app.llm.profiles import (
    PROVIDERS,
    LLMProfile,
    default_base_url,
    env_api_key,
    fetch_model_info,
    fetch_models,
    fetch_models_detailed,
    profile_store,
    prompt_secret,
    resolve_llm_config,
    set_profile_override,
)
from app.storage.db import storage
from app.storage.paths import paths

# Soft context-window estimate for the status bar (Claude-style used/limit).
DEFAULT_CONTEXT_LIMIT = 128_000
CTRL_C_EXIT_WINDOW = 2.0
# Column of the suggestion menu: under the first character after the '> ' prompt.
MENU_LEFT_COLUMN = 1
# Longest startup wait for the provider's context window before the banner prints.
STARTUP_INFO_WAIT = 2.0

SLASH_COMMANDS: list[tuple[str, str]] = [
    ("/help", "Show all commands"),
    ("/status", "Profile, model, timer, tokens"),
    ("/profile", "Switch LLM profile (picker); /profile new creates one"),
    ("/provider", "Alias for /profile"),
    ("/switch", "Alias for /profile"),
    ("/model", "Switch model (picker + filter)"),
    ("/project", "Show or set project root"),
    ("/clear", "Fresh chat session (keep profile)"),
    ("/new", "Alias for /clear"),
    ("/sessions", "List recent chats"),
    ("/resume", "Continue an earlier chat (picker or id)"),
    ("/approvals", "Show or set when write tools ask first: ask, auto or deny"),
    ("/last", "Full arguments and output of the latest tool call (/last 2 = one before)"),
    ("/retry", "Redo the last turn (file changes are kept)"),
    ("/compact", "Summarize history to free up context"),
    ("/cost", "Tokens and estimated cost for this chat"),
    ("/home", "Show ~/.forgeai config path"),
    ("/exit", "Quit the CLI"),
    ("/quit", "Alias for /exit"),
]


@dataclass
class ReplState:
    user_id: str
    session_id: str
    project_root: str
    profile: str | None = None
    started_at: float = field(default_factory=time.monotonic)
    session_started_at: float = field(default_factory=time.monotonic)
    session_tokens: int = 0
    last_turn_tokens: int = 0
    last_turn_seconds: float = 0.0
    turns: int = 0
    context_limit: int = DEFAULT_CONTEXT_LIMIT
    ctrl_c_armed_at: float | None = None
    generating: bool = False
    # True while an approval question is on screen, so the stop-key watcher stays off stdin.
    prompting: bool = False
    # Last session this run actually sent a message in (drives the exit summary).
    chatted_session: str | None = None
    # Model ids last seen from the provider (feeds /model suggestions).
    models: list[str] = field(default_factory=list)
    # Recent tool calls with full arguments/output, for /last.
    tool_log: list[dict] = field(default_factory=list)
    _info_task: asyncio.Task | None = None


def quiet_logging() -> None:
    # The log file keeps everything; only the terminal is quietened.
    console_handler.setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("openai").setLevel(logging.WARNING)


def _c(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m"


def dim(text: str) -> str:
    return _c(text, "2")


def bold(text: str) -> str:
    return _c(text, "1")


def accent(text: str) -> str:
    return _c(text, "38;5;208")


def cyan(text: str) -> str:
    return _c(text, "36")


def green(text: str) -> str:
    return _c(text, "32")


def term_width(fallback: int = 72) -> int:
    try:
        return max(48, min(shutil.get_terminal_size((fallback, 20)).columns, 100))
    except OSError:
        return fallback


def rule() -> None:
    thin_rule()


def format_duration(seconds: float) -> str:
    total = max(0, int(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h{m:02d}m"
    if m:
        return f"{m}m{s:02d}s"
    return f"{s}s"


def format_turn_footer(seconds: float, finished_at: datetime, *, cancelled: bool = False) -> str:
    """One line shown after each reply: how long it took and when it finished."""
    clock = finished_at.strftime("%I:%M %p").lstrip("0")
    verb = "Stopped after" if cancelled else "Done in"
    return f"{verb} {format_duration(seconds)} \u00b7 {clock}"


def format_tokens(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1000:
        val = n / 1000
        text = f"{val:.2f}".rstrip("0").rstrip(".")
        return f"{text}k"
    return str(n)


def token_bar(used: int, limit: int, width: int = 12) -> str:
    if limit <= 0:
        return f"[{'.' * width}] 0%"
    pct = min(1.0, max(0.0, used / limit))
    filled = int(round(width * pct))
    body = "#" * filled + "." * (width - filled)
    return f"[{body}] {int(pct * 100)}%"


def fallback_context_limit() -> int:
    return settings.LLM_CONTEXT_WINDOW or DEFAULT_CONTEXT_LIMIT


async def _load_model_info(state: ReplState) -> None:
    profile = profile_store.resolve_profile(state.profile)
    resolved = resolve_llm_config(state.profile)
    names, window = await fetch_model_info(
        provider=resolved.provider,
        base_url=resolved.base_url,
        api_key=resolved.api_key if profile else None,
        model=resolved.model,
    )
    if names:
        state.models = names
    if window:
        state.context_limit = window


def refresh_model_info(state: ReplState) -> None:
    """Pick up the active model's context window (and model list) in the background.

    The usage bar uses the provider's figure when it reports one, else LLM_CONTEXT_WINDOW,
    else 128k.
    """
    state.context_limit = fallback_context_limit()
    state.models = []
    if state._info_task and not state._info_task.done():
        state._info_task.cancel()
    state._info_task = asyncio.create_task(_load_model_info(state))


def refresh_token_stats(state: ReplState) -> None:
    stats = storage.session_stats(state.session_id)
    state.session_tokens = int(stats.get("context_tokens") or 0)


def print_status_bar(state: ReplState) -> None:
    """Compact Claude-like strip (no heavy dashed sandwich)."""
    resolved = resolve_llm_config(state.profile)
    model = resolved.model or "-"
    used = state.session_tokens
    limit = state.context_limit
    live = format_duration(time.monotonic() - state.started_at)
    chat = format_duration(time.monotonic() - state.session_started_at)
    last = format_duration(state.last_turn_seconds) if state.last_turn_seconds else "-"
    bar = token_bar(used, limit)
    print(
        f"  {cyan('$' + ' ' + model)}  {dim('|')}  "
        f"{dim(format_tokens(used) + '/' + format_tokens(limit))}  {dim('|')}  "
        f"{green(bar)}  {dim('|')}  "
        f"{dim(live)}  {dim('|')}  "
        f"{dim('chat ' + chat)}  {dim('|')}  "
        f"{dim('last ' + last)}"
    )
    if state.last_turn_tokens:
        print(
            f"  {dim('turn +' + format_tokens(state.last_turn_tokens))}  "
            f"{dim('|')}  {dim('turns ' + str(state.turns))}  "
            f"{dim('|')}  {dim(resolved.profile_name or 'env')}"
        )


def print_banner(state: ReplState) -> None:
    resolved = resolve_llm_config(state.profile)
    print_welcome_panel(
        profile=resolved.profile_name or "(env)",
        provider=resolved.provider,
        model=resolved.model or "-",
        project=state.project_root,
        version=settings.APP_VERSION,
    )
    print()


def print_status(state: ReplState) -> None:
    refresh_token_stats(state)
    print()
    print_status_bar(state)
    resolved = resolve_llm_config(state.profile)
    print(f"  {dim('project')}  {state.project_root}")
    print(f"  {dim('session')}  {state.session_id}")
    print(f"  {dim('config')}   {paths.config_home()}")
    print(f"  {dim('provider')} {resolved.provider}")
    print()


def cmd_help() -> None:
    print()
    print(f"  {bold(accent('commands'))}")
    for cmd, desc in SLASH_COMMANDS:
        print(f"  {cyan(cmd):<22} {dim(desc)}")
    print()
    print(f"  {dim('type / for a live filter panel — arrows + enter to pick')}")
    print()


def cmd_home() -> None:
    print(f"{dim('config')}  {paths.config_home()}")
    print(f"{dim('llm')}     {paths.llm_dir()}")
    print(f"{dim('secrets')} {paths.llm_secrets_path()}")


async def cmd_profile_use(state: ReplState, name: str) -> None:
    name = name.strip()
    if not profile_store.get_profile(name):
        print(f"Profile not found: {name}")
        await cmd_profile_pick(state)
        return
    profile_store.set_active(name)
    set_profile_override(name)
    state.profile = name
    refresh_model_info(state)
    resolved = resolve_llm_config(name)
    print(f"{accent('ok')} profile {bold(name)}  {dim(f'{resolved.provider}/{resolved.model}')}")


async def cmd_profile_pick(state: ReplState) -> None:
    items = profile_store.list_profiles()
    if not items:
        print(dim("No profiles. Run: forgeai setup"))
        return
    active = profile_store.get_active_name() or state.profile
    choices = [
        Choice(
            value=p.name,
            label=p.name,
            description=f"{p.provider}/{p.model or '-'}  {p.base_url or ''}".strip(),
        )
        for p in items
    ]
    picked = await select_option("Select profile", choices, current=active)
    if picked is None:
        print(dim("cancelled"))
        return
    await cmd_profile_use(state, picked)


PROVIDER_HINTS = {
    "ollama": "local models",
    "openai": "OpenAI API",
    "anthropic": "Anthropic API (type the model id)",
    "vllm": "OpenAI-compatible vLLM server",
    "openai_compatible": "any OpenAI-compatible /v1 endpoint",
    "litellm": "LiteLLM proxy",
    "azure": "Azure OpenAI-compatible endpoint",
}


async def cmd_profile_new(state: ReplState) -> None:
    """Create a profile without leaving the chat (same steps as `forge setup`)."""

    def ask(label: str, default: str = "") -> str:
        suffix = f" [{default}]" if default else ""
        return input(f"  {label}{suffix}: ").strip() or default

    try:
        name = ask("Profile name")
        if not name:
            print(dim("cancelled"))
            return
        if profile_store.get_profile(name) and ask(
            f"'{name}' exists. Overwrite? (y/N)"
        ).lower() not in {
            "y",
            "yes",
        }:
            print(dim("cancelled"))
            return
    except (EOFError, KeyboardInterrupt):
        print(dim("\n  cancelled"))
        return

    provider = await select_option(
        "Select provider",
        [Choice(value=p, label=p, description=PROVIDER_HINTS.get(p, "")) for p in PROVIDERS],
    )
    if not provider:
        print(dim("cancelled"))
        return

    try:
        base_url = ask("Base URL", default_base_url(provider) or "")
        if not base_url and provider != "anthropic":
            print(f"  {_c('error', '31')} {provider} needs a base URL")
            return
        if provider == "ollama":
            api_key = ask("API key (optional)") or None
        else:
            api_key = prompt_secret("API key (blank = use the one from .env, if set)")
    except (EOFError, KeyboardInterrupt):
        print(dim("\n  cancelled"))
        return

    print(dim("fetching models..."))
    models, error = await fetch_models_detailed(
        provider=provider,
        base_url=base_url or None,
        api_key=api_key or env_api_key(provider, base_url),
    )
    if models:
        model = await select_option(
            f"Select model  ({name})", [Choice(value=m, label=m) for m in models]
        )
    else:
        print(dim(f"Could not fetch models ({error or 'none returned'}); enter a model id."))
        try:
            model = ask("Model", settings.MODEL_NAME)
        except (EOFError, KeyboardInterrupt):
            model = ""
    if not model:
        print(dim("cancelled"))
        return

    try:
        saved = profile_store.upsert_profile(
            LLMProfile(
                name=name,
                provider=provider,
                base_url=base_url or None,
                api_key=api_key,
                model=model,
            ),
            activate=True,
        )
    except ValueError as exc:
        print(f"  {_c('error', '31')} {exc}")
        return
    set_profile_override(saved.name)
    state.profile = saved.name
    refresh_model_info(state)
    print(f"{accent('ok')} profile {bold(saved.name)}  {dim(f'{saved.provider}/{saved.model}')}")


def last_resumable_session(state: ReplState) -> dict | None:
    """The chat this run talked in; None when nothing was sent (don't show old chats)."""
    if not state.chatted_session:
        return None
    return storage.get_session(state.chatted_session)


def format_exit_summary(
    *, title: str, session_id: str, tokens: int, limit: int, elapsed: float
) -> list[str]:
    return [
        f"  {dim('Session')}  {title}",
        f"  {dim('Tokens')}   {format_tokens(tokens)}/{format_tokens(limit)}  "
        f"{dim('|')}  {dim('lived ' + format_duration(elapsed))}",
        f"  {dim('Resume')}   {cyan('forgeai chat --session ' + session_id)}",
        f"  {dim('Latest')}   {cyan('forgeai chat -c')}",
    ]


def print_exit_summary(state: ReplState) -> None:
    session = last_resumable_session(state)
    if not session:
        return
    sid = session["session_id"]
    tokens = int(storage.session_stats(sid).get("context_tokens") or 0)
    print()
    for line in format_exit_summary(
        title=session.get("title") or "CLI chat",
        session_id=sid,
        tokens=tokens,
        limit=state.context_limit,
        elapsed=time.monotonic() - state.started_at,
    ):
        print(line)
    print()


APPROVAL_MODES = {
    "ask": "write tools pause and ask you first",
    "auto": "write tools run without asking",
    "deny": "write tools are never run",
}
APPROVAL_PREVIEW_LINES = 30
TOOL_LOG_LIMIT = 50
LAST_MAX_LINES = 200


def cmd_approvals(arg: str) -> None:
    """Show or change, for this session of the CLI, when write tools ask first."""
    mode = arg.strip().lower()
    if mode and mode not in APPROVAL_MODES:
        print(dim(f"  usage: /approvals [{'|'.join(APPROVAL_MODES)}]"))
        return
    if mode:
        settings.APPROVAL_MODE = mode  # type: ignore[assignment]
        print(f"  {accent('ok')} approvals {bold(mode)}  {dim(APPROVAL_MODES[mode])}")
        return
    print()
    for name, meaning in APPROVAL_MODES.items():
        mark = accent("*") if name == settings.APPROVAL_MODE else " "
        print(f"  {mark} {bold(name):<14} {dim(meaning)}")
    print(dim("  change with /approvals <mode> (until you quit)"))
    print()


APPROVAL_CHOICES = [
    Choice(value="once", label="Allow once"),
    Choice(value="chat", label="Allow for this chat"),
    Choice(value="no", label="Deny"),
]
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def _screen_rows(text: str) -> int:
    """How many terminal rows printed text takes, counting wrapped lines."""
    width = max(shutil.get_terminal_size((100, 24)).columns, 20)
    return sum(max(1, -(-len(_ANSI.sub("", line)) // width)) for line in text.split("\n")[:-1])


async def ask_approval(state: ReplState, payload: dict) -> None:
    """Ask whether a tool may run, then clear the question and pass the answer on."""
    from app.runtime.approvals import approval_broker

    tool = str(payload.get("tool", "tool"))
    block = io.StringIO()
    with contextlib.redirect_stdout(block):
        print()
        print(f"  {accent('?')} {bold('Approval needed')}  {cyan(tool)}")
        print(f"    {payload.get('reason', '')}")
        if payload.get("preview"):
            render.print_diff(
                str(payload["preview"]), indent="    ", max_lines=APPROVAL_PREVIEW_LINES
            )
    sys.stdout.write(block.getvalue())
    sys.stdout.flush()
    state.prompting = True
    try:
        picked = await select_option(
            f"Run this {tool} call?", APPROVAL_CHOICES, erase_when_done=True
        )
    finally:
        state.prompting = False
    if sys.stdout.isatty():
        # The picker erased itself; wipe the question above it too. The tool result that
        # follows shows what happened, so nothing needs to stay on screen.
        sys.stdout.write(f"\x1b[{_screen_rows(block.getvalue())}A\x1b[J")
        sys.stdout.flush()
    # Esc or a dropped prompt is a no: the safe answer.
    allow = picked in {"once", "chat"}
    approval_broker.resolve(
        state.session_id,
        str(payload["call_id"]),
        allow=allow,
        scope="chat" if picked == "chat" else "once",
    )
    if picked == "chat":
        print(dim(f"  {tool}: allowed for the rest of this chat"))


def record_tool_event(state: ReplState, etype: str, payload: dict) -> None:
    """Keep full tool arguments/output (the transcript only shows one clipped line)."""
    if etype == "ToolStarted":
        state.tool_log.append(
            {
                "call_id": payload.get("call_id"),
                "tool": payload.get("tool", "tool"),
                "arguments": payload.get("arguments") or {},
            }
        )
        del state.tool_log[:-TOOL_LOG_LIMIT]
        return
    for entry in reversed(state.tool_log):
        if entry["call_id"] == payload.get("call_id"):
            entry.update(
                success=bool(payload.get("success")),
                output=payload.get("output"),
                error=payload.get("error"),
                diff=payload.get("diff"),
            )
            return


def format_tool_call(entry: dict, max_lines: int = LAST_MAX_LINES) -> list[str]:
    """Full detail of one tool call as printable lines, capped at max_lines."""
    args = {k: v for k, v in entry.get("arguments", {}).items() if not k.startswith("_")}
    if "success" not in entry:
        status = "running or interrupted"
    else:
        status = "ok" if entry["success"] else "failed"
    lines = [f"{entry['tool']}  ({status})", "arguments:"]
    lines += [f"  {line}" for line in json.dumps(args, indent=2, default=str).splitlines()]
    if entry.get("error"):
        lines.append("error:")
        lines += [f"  {line}" for line in str(entry["error"]).splitlines()]
    output = entry.get("output")
    if output not in (None, "", []):
        lines.append("output:")
        text = output if isinstance(output, str) else json.dumps(output, indent=2, default=str)
        lines += [f"  {line}" for line in text.splitlines()]
    if len(lines) > max_lines:
        hidden = len(lines) - max_lines
        lines = [
            *lines[:max_lines],
            f"… {hidden} more lines (full record: data/execution_log.jsonl)",
        ]
    return lines


def cmd_last(state: ReplState, arg: str) -> None:
    if not state.tool_log:
        print(dim("  no tool calls yet in this run"))
        return
    try:
        number = int(arg) if arg else 1
    except ValueError:
        print(dim("usage: /last [n]   (1 = latest, 2 = the one before, ...)"))
        return
    if not 1 <= number <= len(state.tool_log):
        print(dim(f"  only {len(state.tool_log)} tool call(s) recorded"))
        return
    print()
    for line in format_tool_call(state.tool_log[-number]):
        print(f"  {line}")
    print()


def resolve_model_choice(requested: str, models: list[str]) -> tuple[str | None, list[str]]:
    """Match a typed model name against the provider's list.

    Returns (model, []) on an exact or unique partial match, else (None, suggestions).
    """
    wanted = requested.strip().removeprefix("azure/")
    lowered = wanted.lower()
    for candidate in models:
        if candidate == wanted:
            return candidate, []
    for matches in (
        [m for m in models if m.lower() == lowered],
        [m for m in models if m.lower().startswith(lowered)],
        [m for m in models if lowered in m.lower()],
    ):
        if len(matches) == 1:
            return matches[0], []
        if matches:
            return None, matches[:6]
    return None, difflib.get_close_matches(wanted, models, n=5, cutoff=0.5)


async def cmd_model_use(state: ReplState, model: str, *, verify: bool = True) -> None:
    model = model.strip()
    if not model:
        print(dim("usage: /model <name>   (or /model to pick from a list)"))
        return
    profile = profile_store.resolve_profile(state.profile)
    if not profile:
        print("No active profile. Use /profile first.")
        return
    note = ""
    if verify:
        if state._info_task and not state._info_task.done():
            await asyncio.wait({state._info_task}, timeout=6)
        if not state.models:
            names, _window = await fetch_model_info(
                provider=profile.provider,
                base_url=profile.base_url or default_base_url(profile.provider),
                api_key=resolve_llm_config(profile.name).api_key,
            )
            state.models = names
        if state.models:
            chosen, suggestions = resolve_model_choice(model, state.models)
            if chosen is None:
                print(f"  {_c('error', '31')} no model named {bold(model)} on {profile.name}")
                if suggestions:
                    print(f"  {dim('did you mean:')} {', '.join(suggestions)}")
                else:
                    print(f"  {dim('run /model to pick from the list')}")
                return
            model = chosen
        else:
            note = "  (could not verify against the provider)"
    profile.model = model
    profile_store.upsert_profile(profile, activate=True)
    set_profile_override(profile.name)
    state.profile = profile.name
    refresh_model_info(state)
    print(f"{accent('ok')} model {bold(model)}  {dim(f'on {profile.name}{note}')}")


async def cmd_model_pick(state: ReplState) -> None:
    resolved = resolve_llm_config(state.profile)
    profile = profile_store.resolve_profile(state.profile)
    if not profile:
        print(dim("No active profile - run /profile or forgeai setup"))
        return
    print(dim(f"fetching models for {profile.name}..."))
    models = await fetch_models(
        provider=profile.provider,
        base_url=profile.base_url,
        api_key=resolved.api_key,
    )
    if not models:
        print(dim("No models returned from provider (check base URL / API key)."))
        return
    choices = [Choice(value=m, label=m) for m in models]
    picked = await select_option(
        f"Select model  ({profile.name})",
        choices,
        current=resolved.model,
    )
    if picked is None:
        print(dim("cancelled"))
        return
    await cmd_model_use(state, picked, verify=False)


def cmd_project_show(state: ReplState) -> None:
    print(f"{dim('project')} {state.project_root}")


def cmd_project_set(state: ReplState, path: str) -> None:
    root = str(Path(path).expanduser().resolve())
    if not Path(root).is_dir():
        print(f"Not a directory: {root}")
        return
    storage.set_project_root(state.session_id, state.user_id, root)
    state.project_root = root
    print(f"{accent('ok')} project {root}")


def cmd_clear(state: ReplState, *, quiet: bool = False) -> None:
    session = storage.create_session(state.user_id, project_root=state.project_root)
    state.session_id = session["session_id"]
    state.session_started_at = time.monotonic()
    state.session_tokens = 0
    state.last_turn_tokens = 0
    state.last_turn_seconds = 0.0
    state.turns = 0
    if not quiet:
        print()
        print(f"  {accent('ok')} new chat  {dim(state.session_id[:8] + '...')}")
        print()


def _recent(state: ReplState) -> list[dict]:
    return storage.recent_sessions_with_messages(state.user_id)


def cmd_sessions_list(state: ReplState) -> None:
    items = _recent(state)
    if not items:
        print(dim("  no earlier chats"))
        return
    print()
    for item in items:
        mark = accent("*") if item["session_id"] == state.session_id else " "
        print(f"  {mark} {dim(item['session_id'][:8])}  {item['title']}")
    print()


def switch_to_session(state: ReplState, session: dict) -> None:
    state.session_id = session["session_id"]
    root = session.get("project_root")
    if root and Path(root).is_dir():
        state.project_root = root
    state.session_started_at = time.monotonic()
    state.last_turn_tokens = 0
    state.last_turn_seconds = 0.0
    state.turns = 0
    refresh_token_stats(state)


def print_recap(session_id: str, limit: int = 4) -> None:
    """Show the end of a conversation so there is context after resuming."""
    shown = [
        m
        for m in storage.list_messages(session_id)
        if m["role"] in {"user", "assistant"} and m["content"].strip()
    ][-limit:]
    for message in shown:
        who = accent(">") if message["role"] == "user" else dim("<")
        text = " ".join(message["content"].split())
        print(f"  {who} {dim(text[:100] + ('…' if len(text) > 100 else ''))}")


async def cmd_resume(state: ReplState, arg: str) -> None:
    items = _recent(state)
    if arg:
        matches = [i for i in items if i["session_id"].startswith(arg)]
        if len(matches) != 1:
            print(dim(f"  {len(matches)} chats match '{arg}' — see /sessions"))
            return
        picked = matches[0]["session_id"]
    else:
        choices = [
            Choice(value=i["session_id"], label=i["title"], description=i["session_id"][:8])
            for i in items
        ]
        picked = await select_option("Resume chat", choices, current=state.session_id)
        if picked is None:
            print(dim("cancelled"))
            return
    session = storage.get_session(picked)
    if not session:
        return
    switch_to_session(state, session)
    print()
    print(f"  {accent('ok')} resumed {bold(session['title'])}")
    print_recap(picked)
    print()


async def cmd_retry(state: ReplState) -> None:
    last = storage.delete_last_turn(state.session_id)
    if last is None:
        print(dim("  nothing to retry"))
        return
    try:
        await _stream_turn(state, last["content"], attachments=last["attachments"])
    except Exception as exc:  # noqa: BLE001
        print(f"\n  {_c('error', '31')} {exc}")
    refresh_token_stats(state)
    print()


async def cmd_compact(state: ReplState) -> None:
    from app.agents.chat_loop import chat_loop

    print(dim("  summarizing…"))
    try:
        summary = await chat_loop.compact(user_id=state.user_id, session_id=state.session_id)
    except Exception as exc:  # noqa: BLE001
        print(f"  {_c('error', '31')} {exc}")
        return
    if summary is None:
        print(dim("  not enough history to compact"))
        return
    print(f"  {accent('ok')} history compacted  {dim(f'({len(summary)} chars)')}")


def cmd_cost(state: ReplState) -> None:
    stats = storage.session_stats(state.session_id)
    cost = settings.estimate_cost(stats["prompt_tokens"], stats["completion_tokens"])
    print()
    print(f"  {dim('input ')}  {stats['prompt_tokens']:,} tokens")
    print(f"  {dim('output')}  {stats['completion_tokens']:,} tokens")
    if cost is None:
        print(f"  {dim('cost    set LLM_PRICE_INPUT_PER_MTOK / OUTPUT to estimate')}")
    else:
        print(f"  {dim('cost  ')}  ${cost:.4f}")
    print()


async def handle_slash(state: ReplState, line: str) -> bool:
    """Handle a slash command. Returns True if the REPL should exit."""
    parts = line.strip().split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    known = {c for c, _ in SLASH_COMMANDS}
    if cmd.startswith("/") and cmd not in known:
        matches = [c for c, _ in SLASH_COMMANDS if c.startswith(cmd)]
        if len(matches) == 1:
            cmd = matches[0]
        elif len(matches) > 1:
            print(dim(f"ambiguous: {', '.join(matches)}  (use the live / panel)"))
            return False

    if cmd in {"/exit", "/quit", "/q"}:
        return True
    if cmd in {"/help", "/?"}:
        cmd_help()
        return False
    if cmd == "/status":
        print_status(state)
        return False
    if cmd == "/home":
        cmd_home()
        return False
    if cmd in {"/profile", "/provider", "/switch"}:
        if arg.lower() == "new":
            await cmd_profile_new(state)
        elif arg:
            await cmd_profile_use(state, arg)
        else:
            await cmd_profile_pick(state)
        return False
    if cmd == "/model":
        if arg:
            await cmd_model_use(state, arg)
        else:
            await cmd_model_pick(state)
        return False
    if cmd == "/project":
        if arg:
            cmd_project_set(state, arg)
        else:
            cmd_project_show(state)
        return False
    if cmd in {"/clear", "/new"}:
        cmd_clear(state)
        return False
    if cmd == "/sessions":
        cmd_sessions_list(state)
        return False
    if cmd == "/resume":
        await cmd_resume(state, arg)
        return False
    if cmd == "/last":
        cmd_last(state, arg)
        return False
    if cmd == "/approvals":
        cmd_approvals(arg)
        return False
    if cmd == "/retry":
        await cmd_retry(state)
        return False
    if cmd == "/compact":
        await cmd_compact(state)
        return False
    if cmd == "/cost":
        cmd_cost(state)
        return False

    print(f"Unknown command: {cmd}  {dim('(try /help)')}")
    return False


def _arg_candidates(state: ReplState, cmd: str) -> list[tuple[str, str]]:
    """(value, description) suggestions for the argument of a slash command."""
    if cmd in {"/profile", "/provider", "/switch"}:
        items = [("new", "Create a profile")]
        items += [(p.name, f"{p.provider}/{p.model or '-'}") for p in profile_store.list_profiles()]
        return items
    if cmd == "/model":
        return [(m, "") for m in state.models]
    if cmd == "/resume":
        return [(i["session_id"][:8], i["title"]) for i in _recent(state)]
    return []


def _make_completer(state: ReplState | None = None):
    from prompt_toolkit.completion import Completer, Completion

    class SlashCompleter(Completer):
        def get_completions(self, document, complete_event):  # noqa: ANN001, ARG002
            text = document.text_before_cursor
            if not text.startswith("/"):
                return
            if " " in text:
                cmd, _, partial = text.partition(" ")
                if state is None or " " in partial:
                    return
                needle = partial.lower()
                for value, desc in _arg_candidates(state, cmd.lower()):
                    if needle in value.lower():
                        yield Completion(
                            value,
                            start_position=-len(partial),
                            display=value,
                            display_meta=desc,
                        )
                return
            token = text
            needle = token[1:].lower() if len(token) > 1 else ""
            for cmd, desc in SLASH_COMMANDS:
                name = cmd[1:].lower()
                if cmd.startswith(token) or (needle and name.startswith(needle)):
                    yield Completion(
                        cmd,
                        start_position=-len(token),
                        display=cmd,
                        display_meta=desc,
                    )

    return SlashCompleter()


def _pin_completion_menu(session) -> None:  # noqa: ANN001
    """Keep the suggestion menu under the start of the input.

    prompt_toolkit anchors the menu at the cursor, so it slides right with every
    typed character; this pins it to a fixed column instead.
    """
    from prompt_toolkit.layout.containers import Float, FloatContainer
    from prompt_toolkit.layout.menus import CompletionsMenu, MultiColumnCompletionsMenu

    def walk(container) -> None:  # noqa: ANN001
        if isinstance(container, FloatContainer):
            for item in container.floats:
                if isinstance(item, Float) and isinstance(
                    item.content, CompletionsMenu | MultiColumnCompletionsMenu
                ):
                    item.xcursor = False
                    item.left = MENU_LEFT_COLUMN
        for child in container.get_children():
            walk(child)

    walk(session.layout.container)


def _make_key_bindings():
    from prompt_toolkit.filters import has_completions
    from prompt_toolkit.key_binding import KeyBindings

    kb = KeyBindings()

    @kb.add("enter", filter=has_completions)
    def _accept_completion(event) -> None:  # noqa: ANN001
        buff = event.current_buffer
        state = buff.complete_state
        if state and state.current_completion:
            buff.apply_completion(state.current_completion)
        buff.validate_and_handle()

    @kb.add("escape", eager=True)
    def _escape(event) -> None:  # noqa: ANN001
        buff = event.current_buffer
        if buff.complete_state:
            buff.cancel_completion()
            return
        if buff.text:
            buff.reset()
            return
        # Idle ESC: ignore (generation ESC handled separately).
        pass

    return kb


def _poll_cancel_key() -> str | None:
    """Non-blocking key read for ESC / Ctrl+C during generation (Windows + POSIX)."""
    try:
        if sys.platform == "win32":
            import msvcrt

            if not msvcrt.kbhit():
                return None
            ch = msvcrt.getwch()
            if ch in ("\x00", "\xe0"):
                msvcrt.getwch()
                return None
            return ch
        import select

        if select.select([sys.stdin], [], [], 0)[0]:
            return sys.stdin.read(1)
    except Exception:  # noqa: BLE001
        return None
    return None


async def _stream_turn(state: ReplState, text: str, attachments: list[str] | None = None) -> dict:
    """Run one agent turn while live-rendering the streamed transcript.

    Subscribes to the engine event bus and renders content/thinking/tool
    activity as it arrives (Claude Code / Hermes style), with a spinner shown
    only while we wait for the first visible output. ESC / Ctrl+C requests a
    graceful cancel.
    """
    from app.agents.chat_loop import chat_loop

    state.chatted_session = state.session_id
    resolved = resolve_llm_config(state.profile)
    printer = TurnPrinter(resolved.model or "-")
    queue = chat_loop.subscribe(state.session_id)
    stop = asyncio.Event()
    start = time.monotonic()
    state.generating = True

    run_task = asyncio.create_task(
        chat_loop.run(
            user_id=state.user_id,
            session_id=state.session_id,
            content=text,
            attachments=attachments,
        )
    )

    async def watch_keys() -> None:
        while not stop.is_set():
            if state.prompting:
                await asyncio.sleep(0.05)
                continue
            key = await asyncio.to_thread(_poll_cancel_key)
            if key in {"\x1b", "\x03"}:  # ESC or Ctrl+C
                chat_loop.request_cancel(state.session_id)
                return
            await asyncio.sleep(0.05)

    watch_task = asyncio.create_task(watch_keys())

    frames = ["|", "/", "-", "\\"]
    spin_i = 0
    spinning = False

    def clear_spinner() -> None:
        nonlocal spinning
        if spinning:
            # Erase the line instead of writing spaces, which would stay as trailing padding.
            sys.stdout.write("\r\033[2K")
            sys.stdout.flush()
            spinning = False

    try:
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=0.1)
            except TimeoutError:
                if run_task.done() and queue.empty():
                    break
                spinning = True
                elapsed = format_duration(time.monotonic() - start)
                sys.stdout.write(
                    f"\r  {accent(frames[spin_i % len(frames)])} "
                    f"{dim('forging')} {elapsed}  {dim('|')}  "
                    f"{dim('esc/ctrl+c stop')}   "
                )
                sys.stdout.flush()
                spin_i += 1
                continue

            etype = event.get("type")
            payload = event.get("payload", {})

            if etype in {"ModelThinking", "AssistantThinking", "SessionTitle", "UserMessage"}:
                continue

            clear_spinner()

            if etype == "ThinkingDelta":
                printer.thinking_delta(str(payload.get("delta", "")))
            elif etype == "ContentDelta":
                printer.content_delta(str(payload.get("delta", "")))
            elif etype == "ToolStarted":
                record_tool_event(state, "ToolStarted", payload)
                printer.tool_started(payload)
            elif etype == "ToolApprovalRequested":
                await ask_approval(state, payload)
            elif etype == "ToolFinished":
                record_tool_event(state, "ToolFinished", payload)
                printer.tool_finished(payload)
            elif etype == "AssistantMessage":
                # Non-streaming providers only deliver full content here.
                if not printer.saw_content:
                    printer.content_delta(str(payload.get("content", "")))
            elif etype in {"ChatCompleted", "ChatCancelled"}:
                break
    finally:
        stop.set()
        clear_spinner()
        watch_task.cancel()
        try:
            await watch_task
        except asyncio.CancelledError:
            pass
        printer.finish()
        chat_loop.unsubscribe(state.session_id, queue)
        result = await run_task
        state.generating = False
        state.last_turn_seconds = time.monotonic() - start

    return result


async def run_repl(state: ReplState) -> None:
    from prompt_toolkit import PromptSession
    from prompt_toolkit.formatted_text import HTML
    from prompt_toolkit.history import FileHistory
    from prompt_toolkit.shortcuts import CompleteStyle
    from prompt_toolkit.styles import Style

    from app.agents.chat_loop import chat_loop

    quiet_logging()
    ensure_utf8_stdio()
    from app.cli.render import refresh_glyphs

    refresh_glyphs()
    if state.profile:
        set_profile_override(state.profile)
    else:
        active = profile_store.get_active_name()
        if active:
            set_profile_override(active)
            state.profile = active

    refresh_token_stats(state)
    refresh_model_info(state)
    # The banner's usage line is printed once, so give the lookup a moment to land first.
    if state._info_task:
        await asyncio.wait({state._info_task}, timeout=STARTUP_INFO_WAIT)
    print_banner(state)

    history = FileHistory(str(paths.cli_history_path()))
    pt_style = Style.from_dict(
        {
            "prompt": "#ffaf5f bold",
            "bottom-toolbar": "noreverse #a8b2c0",
            "completion-menu": "bg:#1a1f27 #d6dde8",
            "completion-menu.completion": "bg:#1a1f27 #d6dde8",
            "completion-menu.completion.current": "bg:#4a3728 #ffffff",
            "completion-menu.meta.completion": "bg:#1a1f27 #808080",
            "completion-menu.meta.completion.current": "bg:#4a3728 #ffd7a0",
        }
    )

    def bottom_toolbar():
        resolved = resolve_llm_config(state.profile)
        chat = format_duration(time.monotonic() - state.session_started_at)
        last = format_duration(state.last_turn_seconds) if state.last_turn_seconds else "-"
        used = format_tokens(state.session_tokens)
        limit = format_tokens(state.context_limit)
        model = html.escape(resolved.model or "-")
        profile = html.escape(resolved.profile_name or "env")
        bar = token_bar(state.session_tokens, state.context_limit)
        armed = state.ctrl_c_armed_at
        if armed is not None and time.monotonic() - armed <= CTRL_C_EXIT_WINDOW:
            return HTML("<b>Press Ctrl+C again to exit</b>")
        return HTML(
            f"<b>$ {model}</b> ({profile}) | {used}/{limit} {bar} | "
            f"turns {state.turns} | last {last} | chat {chat} | "
            f"/ for commands | esc stop | ctrl+c x2 exit"
        )

    session = PromptSession(
        HTML("<prompt>></prompt> "),
        history=history,
        completer=_make_completer(state),
        complete_while_typing=True,
        complete_style=CompleteStyle.COLUMN,
        bottom_toolbar=bottom_toolbar,
        style=pt_style,
        # Prefix history search disables complete_while_typing in prompt_toolkit.
        enable_history_search=False,
        key_bindings=_make_key_bindings(),
        refresh_interval=0.5,
    )
    _pin_completion_menu(session)

    while True:
        try:
            text = (await session.prompt_async()).strip()
            state.ctrl_c_armed_at = None
        except EOFError:
            print()
            break
        except KeyboardInterrupt:
            now = time.monotonic()
            armed = state.ctrl_c_armed_at
            if armed is not None and (now - armed) <= CTRL_C_EXIT_WINDOW:
                print()
                print(dim("  exit"))
                break
            # The toolbar shows the "press again" hint; nothing is printed or created.
            state.ctrl_c_armed_at = now
            continue

        if not text:
            continue

        if text.startswith("/"):
            if await handle_slash(state, text):
                break
            continue

        # Claude-like: don't re-box the prompt; just a thin turn divider.
        print()
        rule()

        before = state.session_tokens
        try:
            result = await _stream_turn(state, text)
        except KeyboardInterrupt:
            chat_loop.request_cancel(state.session_id)
            print(f"\n  {dim('stopped')}")
            print()
            continue
        except Exception as exc:  # noqa: BLE001
            print(f"\n  {_c('error', '31')} {exc}")
            print()
            continue

        cancelled = bool(result.get("cancelled"))
        stats = result.get("stats") or {}
        after = int(stats.get("context_tokens") or 0)
        state.last_turn_tokens = max(0, after - before)
        state.session_tokens = after
        state.turns += 1

        print()
        footer = format_turn_footer(state.last_turn_seconds, datetime.now(), cancelled=cancelled)
        print(f"  {accent(render.G['think'])} {dim(footer)}")
        rule()
        print()

    print_exit_summary(state)
