import asyncio
import ipaddress
import time
from urllib.parse import urlsplit

from app.core.config import settings
from app.schemas.tool_manifest import ToolManifest
from app.schemas.tool_result import ToolResult
from app.tools.base import BaseTool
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


async def check_url(url: str) -> None:
    """
    Allow only http(s) URLs that resolve to public addresses.

    Raises ValueError otherwise. This does not defend against DNS rebinding.
    """
    parsed = urlsplit(url)
    if parsed.scheme in {"data", "blob", "about"}:
        return
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Only http and https URLs are allowed.")
    if settings.BROWSER_ALLOW_PRIVATE:
        return
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(parsed.hostname, None)
    except OSError as exc:
        raise ValueError(f"Cannot resolve host: {parsed.hostname}") from exc
    for info in infos:
        if not ipaddress.ip_address(info[4][0].split("%")[0]).is_global:
            raise ValueError(
                f"Blocked non-public address for host {parsed.hostname}. "
                "Set BROWSER_ALLOW_PRIVATE=true to allow it."
            )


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
                raise ValueError(
                    "Unsupported action. Use navigate, content, or screenshot."
                )

            if not url:
                raise ValueError("URL is required.")

            timeout_ms = settings.BROWSER_TIMEOUT_SECONDS * 1000

            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(headless=True)
                try:
                    page = await browser.new_page()

                    async def guard(route):
                        try:
                            await check_url(route.request.url)
                        except ValueError:
                            await route.abort()
                        else:
                            await route.continue_()

                    await check_url(url)
                    await page.route("**/*", guard)
                    await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                    # Redirect hops bypass the route handler, so check where we landed.
                    await check_url(page.url)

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
            return ToolResult(
                success=False,
                error=str(e),
                execution_time=time.perf_counter() - start,
            )
