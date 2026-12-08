"""Streaming markdown + tool-activity renderer for the ForgeAI CLI.

Turns the raw engine event stream (``ContentDelta`` / ``ThinkingDelta`` /
``ToolStarted`` / ``ToolFinished``) into a Claude Code / Hermes-style live
transcript:

    ⏺ ForgeAI  qwen3-vl:2b
    ✻ thinking
    │ deciding which tool to call…

    ⏺ terminal  ls -la
      ⎿ ✓ total 42 …

    Here is the **answer** with a code block:
    ┌─ python
    │ print("hi")
    └────────

Rendering is incremental and line-buffered so it stays correct while tokens
stream in. Everything is plain ANSI so it works without extra dependencies.
"""

from __future__ import annotations

import json
import re
import sys

# ─── glyphs (UTF-8 with ASCII fallback for legacy code pages) ────────────────


def _supports(text: str) -> bool:
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        text.encode(encoding)
        return True
    except (UnicodeEncodeError, LookupError):
        return False


_FANCY = {
    "run": "⏺",
    "think": "✻",
    "result": "⎿",
    "bullet": "•",
    "check": "✓",
    "cross": "✗",
    "code_tl": "┌─",
    "code_bar": "│ ",
    "code_br": "└" + "─" * 8,
    "quote": "┃ ",
    "hr": "─",
}
_PLAIN = {
    "run": "*",
    "think": "*",
    "result": "\\_",
    "bullet": "*",
    "check": "OK",
    "cross": "X",
    "code_tl": "+-",
    "code_bar": "| ",
    "code_br": "+" + "-" * 8,
    "quote": "| ",
    "hr": "-",
}


def _glyphs() -> dict[str, str]:
    return _FANCY if _supports("".join(_FANCY.values())) else _PLAIN


G = _glyphs()


def refresh_glyphs() -> None:
    """Recompute glyph set after stdout encoding is (re)configured to UTF-8."""
    global G
    G = _glyphs()


# ─── ANSI helpers ────────────────────────────────────────────────────────────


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


def red(text: str) -> str:
    return _c(text, "31")


def code_tint(text: str) -> str:
    return _c(text, "38;5;150")


# ─── inline + line markdown ──────────────────────────────────────────────────

_INLINE_CODE = re.compile(r"`([^`]+)`")
_BOLD = re.compile(r"\*\*([^*]+)\*\*|__([^_]+)__")
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_BULLET = re.compile(r"^([*\-+])\s+(.*)$")
_NUMBERED = re.compile(r"^(\d+)[.)]\s+(.*)$")
_HR = re.compile(r"^([-*_])\1{2,}$")


def _inline(text: str) -> str:
    """Apply inline markdown (``code``, **bold**) with ANSI styling."""
    text = _INLINE_CODE.sub(lambda m: cyan(m.group(1)), text)
    text = _BOLD.sub(lambda m: bold(m.group(1) or m.group(2)), text)
    return text


def render_md_line(line: str) -> str:
    """Render a single non-code markdown line to an ANSI string."""
    lead = len(line) - len(line.lstrip(" "))
    pad = " " * lead
    stripped = line.strip()

    if not stripped:
        return ""

    if _HR.match(stripped):
        return dim(G["hr"] * 48)

    m = _HEADING.match(stripped)
    if m:
        return pad + bold(accent(m.group(2)))

    m = _BULLET.match(stripped)
    if m:
        return pad + accent(G["bullet"] + " ") + _inline(m.group(2))

    m = _NUMBERED.match(stripped)
    if m:
        return pad + accent(f"{m.group(1)}. ") + _inline(m.group(2))

    if stripped.startswith("> "):
        return pad + dim(G["quote"]) + dim(_inline(stripped[2:]))

    return pad + _inline(line.rstrip())


class MarkdownStreamRenderer:
    """Line-buffered markdown renderer that prints as text streams in."""

    def __init__(self, indent: str = "  ") -> None:
        self.indent = indent
        self._buf = ""
        self._in_code = False
        self._code_lang = ""

    def feed(self, text: str) -> None:
        if not text:
            return
        self._buf += text
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            self._emit_line(line)

    def flush(self) -> None:
        if self._buf:
            self._emit_line(self._buf)
            self._buf = ""
        if self._in_code:
            print(self.indent + dim(G["code_br"]))
            self._in_code = False

    def _emit_line(self, line: str) -> None:
        if line.strip().startswith("```"):
            if not self._in_code:
                self._in_code = True
                self._code_lang = line.strip()[3:].strip()
                label = f" {self._code_lang}" if self._code_lang else ""
                print(self.indent + dim(G["code_tl"] + label))
            else:
                self._in_code = False
                self._code_lang = ""
                print(self.indent + dim(G["code_br"]))
            return

        if self._in_code:
            print(self.indent + dim(G["code_bar"]) + code_tint(line))
            return

        print(self.indent + render_md_line(line))


def render_markdown(text: str, indent: str = "  ") -> None:
    """Render a complete markdown string (used for one-shot output)."""
    renderer = MarkdownStreamRenderer(indent=indent)
    renderer.feed(text.rstrip("\n") + "\n")
    renderer.flush()


# ─── tool activity summaries ─────────────────────────────────────────────────

_ARG_KEYS = ("command", "pattern", "code", "expression", "query", "path", "url", "action")


def summarize_args(args: dict) -> str:
    """One-line preview of a tool call's most relevant argument."""
    args = {k: v for k, v in (args or {}).items() if not k.startswith("_")}
    for key in _ARG_KEYS:
        if key in args and isinstance(args[key], str):
            return _clip(args[key].replace("\n", " "), 72)
    if not args:
        return ""
    return _clip(json.dumps(args, default=str), 72)


# Errors are what you need to read, so they get more room than normal output.
ERROR_PREVIEW_WIDTH = 160


def summarize_result(payload: dict) -> str:
    """One-line preview of a tool result."""
    if payload.get("error"):
        return _clip(str(payload["error"]).replace("\n", " "), ERROR_PREVIEW_WIDTH)
    output = payload.get("output")
    if isinstance(output, str):
        return _clip(output.replace("\n", " ").strip(), 72) or "(no output)"
    if output is None:
        return "ok"
    return _clip(json.dumps(output, default=str), 72)


def _clip(text: str, width: int) -> str:
    text = text.strip()
    if len(text) <= width:
        return text
    return text[: width - 1] + "…"


def print_diff(diff: str, indent: str = "     ", max_lines: int = 20) -> None:
    lines = [line for line in diff.splitlines() if not line.startswith(("--- ", "+++ "))]
    for line in lines[:max_lines]:
        if line.startswith("+"):
            print(indent + green(_clip_line(line)))
        elif line.startswith("-"):
            print(indent + red(_clip_line(line)))
        else:
            print(indent + dim(_clip_line(line)))
    if len(lines) > max_lines:
        print(indent + dim(f"… {len(lines) - max_lines} more lines"))


def _clip_line(line: str, width: int = 100) -> str:
    """Like _clip, but keeps the leading spaces that matter in code."""
    return line if len(line) <= width else line[: width - 1] + "…"


# ─── live turn printer ───────────────────────────────────────────────────────


class TurnPrinter:
    """Renders a single assistant turn from streamed engine events."""

    def __init__(self, model: str, indent: str = "  ") -> None:
        self.model = model
        self.indent = indent
        self._mode: str | None = None  # 'thinking' | 'content'
        self._md = MarkdownStreamRenderer(indent=indent)
        self._think_buf = ""
        self._header_done = False
        self.saw_content = False

    def _header(self) -> None:
        if self._header_done:
            return
        print()
        print(f"{self.indent}{accent(G['run'])} {bold('ForgeAI')}  {dim(self.model)}")
        self._header_done = True

    def _end_segment(self) -> None:
        if self._mode == "content":
            self._md.flush()
        elif self._mode == "thinking":
            self._flush_thinking()
        self._mode = None

    def _flush_thinking(self) -> None:
        if self._think_buf:
            print(f"{self.indent}{dim(G['code_bar'] + self._think_buf.rstrip())}")
            self._think_buf = ""

    def thinking_delta(self, text: str) -> None:
        if self._mode != "thinking":
            self._end_segment()
            self._header()
            print(f"{self.indent}{dim(G['think'] + ' thinking')}")
            self._mode = "thinking"
        self._think_buf += text
        while "\n" in self._think_buf:
            line, self._think_buf = self._think_buf.split("\n", 1)
            print(f"{self.indent}{dim(G['code_bar'] + line)}")

    def content_delta(self, text: str) -> None:
        if self._mode != "content":
            self._end_segment()
            self._header()
            print()
            self._mode = "content"
        self.saw_content = True
        self._md.feed(text)

    def tool_started(self, payload: dict) -> None:
        self._end_segment()
        self._header()
        name = payload.get("tool", "tool")
        preview = summarize_args(payload.get("arguments") or {})
        print()
        line = f"{self.indent}{cyan(G['run'])} {bold(name)}"
        if preview:
            line += f"  {dim(preview)}"
        print(line)

    def tool_finished(self, payload: dict) -> None:
        ok = bool(payload.get("success"))
        mark = green(G["check"]) if ok else red(G["cross"])
        summary = summarize_result(payload)
        print(f"{self.indent}  {dim(G['result'])} {mark} {dim(summary)}")
        if payload.get("diff"):
            print_diff(str(payload["diff"]), indent=self.indent + "     ")

    def finish(self) -> None:
        self._end_segment()
