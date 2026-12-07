"""`forge doctor`: check the things setup problems usually come from."""

from __future__ import annotations

import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.cli.render import accent, bold, dim, green, red
from app.core.config import settings
from app.llm.profiles import fetch_models_detailed, resolve_llm_config
from app.runtime.sandbox import sandbox_manager


@dataclass
class Check:
    name: str
    status: str  # "ok" | "warn" | "fail"
    detail: str


def check_python() -> Check:
    version = ".".join(map(str, sys.version_info[:3]))
    return Check("python", "ok" if sys.version_info >= (3, 11) else "fail", version)


def check_data_dir() -> Check:
    try:
        with tempfile.TemporaryFile(dir=settings.forge_home):
            pass
    except OSError as exc:
        return Check("data folder", "fail", str(exc))
    return Check("data folder", "ok", str(settings.forge_home))


async def check_llm() -> Check:
    resolved = resolve_llm_config()
    label = f"{resolved.provider}/{resolved.model}"
    if resolved.provider == "anthropic":
        status = "ok" if resolved.api_key else "fail"
        return Check("llm", status, f"{label} (key {'set' if resolved.api_key else 'missing'})")
    models, error = await fetch_models_detailed(
        provider=resolved.provider, base_url=resolved.base_url, api_key=resolved.api_key
    )
    if error:
        return Check("llm", "fail", f"{label}: {error}")
    if models and resolved.model not in models:
        return Check("llm", "warn", f"{label}: server is up but does not list this model")
    return Check("llm", "ok", label)


def check_sandbox() -> Check:
    status = sandbox_manager.get_backend_status()
    if status["error"]:
        return Check("sandbox", "fail", status["error"])
    if status["effective"] == "local":
        return Check("sandbox", "warn", "local: commands run on this machine without isolation")
    return Check("sandbox", "ok", status["effective"])


def check_browser() -> Check:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            installed = Path(playwright.chromium.executable_path).exists()
    except Exception as exc:  # noqa: BLE001
        return Check("browser tool", "warn", f"unavailable: {exc}")
    if not installed:
        return Check("browser tool", "warn", "run: playwright install chromium")
    return Check("browser tool", "ok", "chromium installed")


def check_node() -> Check:
    if shutil.which("npm"):
        return Check("web ui", "ok", "npm found")
    return Check("web ui", "warn", "npm not found; `forge ui` needs Node.js")


async def run_doctor() -> bool:
    """Print every check. Returns False if any failed."""
    import asyncio

    checks = [
        check_python(),
        check_data_dir(),
        await check_llm(),
        check_sandbox(),
        # Playwright's sync API cannot run inside an event loop.
        await asyncio.to_thread(check_browser),
        check_node(),
    ]
    marks = {"ok": green("ok  "), "warn": accent("warn"), "fail": red("FAIL")}
    print()
    print(f"  {bold(accent('doctor'))}")
    print()
    for check in checks:
        print(f"  {marks[check.status]}  {check.name:14} {dim(check.detail)}")
    print()
    return all(check.status != "fail" for check in checks)
