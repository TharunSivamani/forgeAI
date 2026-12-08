import asyncio
import time
from contextlib import nullcontext
from urllib.parse import urlsplit

from app.core.config import settings
from app.schemas.tool_manifest import ToolManifest
from app.schemas.tool_result import ToolResult
from app.tools.base import BaseTool
from app.tools.browser.proxy import BLOCKED_HEADER, GuardProxy, public_addresses
from app.tools.filesystem.paths import get_workspace_root, resolve_workspace_path

manifest = ToolManifest(
    name="browser",
    description=(
        "Browser via Playwright. action=navigate: open url; "
        "action=content: return page text for url; "
        "action=screenshot: save screenshot of url to path."
    ),
    keywords=[
        "browser",
        "browse",
        "navigate",
        "webpage",
        "website",
        "screenshot",
        "playwright",
        "url",
        "open",
    ],
    permissions=["browser.navigate", "browser.screenshot"],
    parameters={
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["navigate", "content", "screenshot"],
                "description": "What to do in the browser",
            },
            "url": {
                "type": "string",
                "description": "Page URL (required for navigate/content/screenshot)",
            },
            "path": {
                "type": "string",
                "description": "Workspace-relative path for screenshot output (default screenshot.png)",
                "default": "screenshot.png",
            },
        },
        "required": ["action"],
        "additionalProperties": False,
    },
)


MAX_BROWSERS = 2
_browser_slots: dict[asyncio.AbstractEventLoop, asyncio.Semaphore] = {}


def _browser_slot() -> asyncio.Semaphore:
    # One per event loop: a semaphore cannot be shared between loops.
    loop = asyncio.get_running_loop()
    if loop not in _browser_slots:
        _browser_slots[loop] = asyncio.Semaphore(MAX_BROWSERS)
    return _browser_slots[loop]


async def check_url(url: str) -> None:
    """
    Allow only http(s) URLs that resolve to public addresses.

    Raises ValueError otherwise. Later requests are checked by GuardProxy.
    """
    parsed = urlsplit(url)
    if parsed.scheme in {"data", "blob", "about"}:
        return
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Only http and https URLs are allowed.")
    if settings.BROWSER_ALLOW_PRIVATE:
        return
    await public_addresses(parsed.hostname, parsed.port or 0)


async def _goto(page, url: str, proxy: GuardProxy | None) -> None:
    blocked = "Blocked: the page led to a non-public address ({})."
    try:
        response = await page.goto(
            url,
            wait_until="domcontentloaded",
            timeout=settings.BROWSER_TIMEOUT_SECONDS * 1000,
        )
    except Exception:
        if proxy and proxy.blocked:
            raise ValueError(blocked.format(proxy.blocked[-1])) from None
        raise
    if proxy and response and response.headers.get(BLOCKED_HEADER):
        raise ValueError(blocked.format(proxy.blocked[-1]))


def _launch_options(proxy: GuardProxy | None) -> dict:
    if proxy is None:
        return {}
    return {
        # "<-loopback>" stops Chromium from skipping the proxy for localhost.
        "proxy": {"server": proxy.url, "bypass": "<-loopback>"},
        "args": ["--force-webrtc-ip-handling-policy=disable_non_proxied_udp"],
    }


class BrowserTool(BaseTool):
    manifest = manifest

    async def execute(
        self,
        action: str,
        url: str | None = None,
        path: str = "screenshot.png",
    ) -> ToolResult:
        start = time.perf_counter()

        try:
            try:
                from playwright.async_api import async_playwright
            except ImportError as exc:
                raise RuntimeError(
                    "Playwright is not installed. Run: pip install playwright "
                    "&& playwright install chromium"
                ) from exc

            action = action.lower().strip()
            if action not in {"navigate", "content", "screenshot"}:
                raise ValueError("Unsupported action. Use navigate, content, or screenshot.")

            if not url:
                raise ValueError("URL is required.")

            await check_url(url)
            guard = nullcontext() if settings.BROWSER_ALLOW_PRIVATE else GuardProxy()

            async with _browser_slot(), guard as proxy, async_playwright() as playwright:
                browser = await playwright.chromium.launch(headless=True, **_launch_options(proxy))
                try:
                    page = await browser.new_page()
                    await _goto(page, url, proxy)

                    if action == "navigate":
                        output = {
                            "url": page.url,
                            "title": await page.title(),
                        }
                    elif action == "content":
                        text = await page.inner_text("body")
                        output = {
                            "url": page.url,
                            "title": await page.title(),
                            "text": text[: settings.BROWSER_MAX_TEXT_CHARS],
                        }
                    else:
                        target = resolve_workspace_path(path)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        await page.screenshot(path=str(target), full_page=True)
                        relative = str(target.relative_to(get_workspace_root()))
                        output = {
                            "url": page.url,
                            "title": await page.title(),
                            "screenshot": relative,
                        }
                finally:
                    await browser.close()

            return ToolResult(
                success=True,
                output=output,
                execution_time=time.perf_counter() - start,
                metadata={"action": action},
            )

        except Exception as e:
            message = str(e)
            if "Executable doesn't exist" in message:
                message = "Browser is not installed. Run: playwright install chromium"
            return ToolResult(
                success=False,
                error=message,
                execution_time=time.perf_counter() - start,
            )
