"""
Browser smoke test: the real web UI against the real API, with a fake model.

    cd frontend && NEXT_PUBLIC_API_URL=http://127.0.0.1:8765 npm run build && cd ..
    python scripts/ui_smoke.py

To test API key mode, set SMOKE_API_KEY for this script and NEXT_PUBLIC_API_KEY
(same value) for the build. SMOKE_CHANNEL=msedge uses an installed browser.
"""

import base64
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright

API = "http://127.0.0.1:8765"
UI = "http://127.0.0.1:3555"
KEY = os.environ.get("SMOKE_API_KEY", "")
PIXEL = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJ"
    "AAAADUlEQVR42mP8z8BQDwAEhQGAhWpKIQAAAABJRU5ErkJggg=="
)

repo = Path(__file__).resolve().parents[1]
scratch = Path(tempfile.mkdtemp(prefix="forge-smoke-"))
home = scratch / "home"
project = scratch / "project"
project.mkdir()
notes = project / "notes.txt"
notes.write_text("colour = red\n")
pixel = scratch / "pixel.png"
pixel.write_bytes(base64.b64decode(PIXEL))


class FakeOllama(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self._send([{"models": [{"name": "qwen3-vl:2b-thinking"}]}])

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        last = body["messages"][-1]
        text = str(last.get("content"))
        done = {"done": True, "prompt_eval_count": 1200, "eval_count": 80}
        if "sidebar title" in text:
            chunks = [{"message": {"content": "Smoke title"}}]
        elif last["role"] == "tool":
            time.sleep(2.5)  # long enough to see the live card
            chunks = [{"message": {"content": "Changed it.\n\n```python\nprint('blue')\n```"}}]
        elif "slow" in text:
            time.sleep(6)
            chunks = [{"message": {"content": "late"}}]
        else:
            arguments = {"path": "notes.txt", "old_string": "red", "new_string": "blue"}
            call = {"function": {"name": "patch", "arguments": arguments}}
            chunks = [{"message": {"content": "", "tool_calls": [call]}}]
        self._send([*chunks, done])

    def _send(self, rows):
        self.send_response(200)
        self.end_headers()
        for row in rows:
            self.wfile.write((json.dumps(row) + "\n").encode())


results: list[str] = []


def check(name, condition):
    """Run an assertion (or an expect() call) and record the outcome."""
    try:
        outcome = condition()
        if outcome is False:
            raise AssertionError("condition was false")
        results.append(f"PASS  {name}")
    except Exception as exc:  # noqa: BLE001
        results.append(f"FAIL  {name}: {str(exc).splitlines()[0][:150]}")


def wait_for(url):
    for _ in range(100):
        try:
            httpx.get(url, timeout=2)
            return
        except httpx.HTTPError:
            time.sleep(0.3)
    raise SystemExit(f"not up: {url}")


def run_checks(client, session_id, page):
    errors: list[str] = []
    urls: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda r: urls.append(r.url))
    page.goto(f"{UI}/?session={session_id}")
    box = page.get_by_placeholder("Message ForgeAI")
    expect(box).to_be_enabled(timeout=30000)
    answer = page.get_by_text("Changed it.")
    stop = page.get_by_text("Stop generating")

    box.fill("make it blue")
    box.press("Enter")
    check("live reply appears", lambda: expect(stop).to_be_visible())
    check(
        "live diff shown",
        lambda: expect(page.get_by_text("+colour = blue")).to_be_visible(timeout=2000),
    )
    check("final answer", lambda: expect(answer).to_be_visible(timeout=15000))
    check("file really edited", lambda: "blue" in notes.read_text())
    check("usage shown", lambda: expect(page.get_by_text("2.6k tok").first).to_be_visible())
    check(
        "title applied",
        lambda: expect(page.get_by_role("heading", name="Smoke title")).to_be_visible(),
    )
    copy = page.locator(".forge-md button", has_text="Copy")
    check("code copy button", lambda: expect(copy).to_have_count(1))

    box.press("ArrowUp")
    check("up arrow recalls message", lambda: expect(box).to_have_value("make it blue"))
    box.fill("")

    page.keyboard.press("Control+k")
    search = page.get_by_placeholder("Search chats")
    check("ctrl+k focuses search", lambda: expect(search).to_be_focused())
    search.fill("zzz")
    check("search filters", lambda: expect(page.get_by_text("No matches")).to_be_visible())
    search.press("Escape")

    notes.write_text("colour = red\n")
    page.get_by_role("button", name="Retry").click()
    check("retry re-runs", lambda: expect(answer).to_be_visible(timeout=15000))
    time.sleep(7)
    messages = client.get(f"/sessions/{session_id}/messages").json()["messages"]
    roles = [m["role"] for m in messages]
    check("retry replaced the turn", lambda: roles == ["user", "assistant", "tool", "assistant"])

    box.fill("slow one")
    box.press("Enter")
    expect(stop).to_be_visible()
    time.sleep(0.5)
    page.keyboard.press("Escape")
    check("escape stops", lambda: expect(stop).to_have_count(0, timeout=4000))
    check("composer unlocks", lambda: expect(box).to_be_enabled())

    # The browser loads attached images itself, so with a key this needs the cookie.
    time.sleep(6)
    page.locator("input[type=file]").set_input_files(str(pixel))
    box.fill("slow look at this")
    box.press("Enter")
    time.sleep(9)
    page.reload()
    expect(box).to_be_enabled(timeout=30000)
    image = page.locator('img[alt="pixel.png"]').first
    check("attached image shown", lambda: expect(image).to_be_visible())
    page.wait_for_timeout(1000)
    check("attached image loads", lambda: image.evaluate("i => i.naturalWidth") == 1)
    check("no key in any URL", lambda: not (KEY and any(KEY in url for url in urls)))

    with page.expect_download() as download:
        page.get_by_role("button", name="Export chat (JSON)").click()
    exported = json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
    check("export has messages", lambda: bool(exported["messages"]))

    search.fill("make it blue")
    page.wait_for_timeout(800)
    check(
        "search finds message text", lambda: expect(page.get_by_text("No matches")).to_have_count(0)
    )
    search.press("Escape")

    page.set_viewport_size({"width": 900, "height": 900})
    page.reload()
    expect(box).to_be_enabled(timeout=30000)
    panel = page.get_by_label("Project files")
    check("narrow: panel starts closed", lambda: expect(panel).to_be_hidden())
    page.get_by_role("button", name="Show project panel").click()
    check("narrow: panel opens as a drawer", lambda: expect(panel).to_be_visible())
    page.get_by_role("button", name="Close project panel").click()
    page.set_viewport_size({"width": 1500, "height": 950})

    delete = page.get_by_role("button", name="Delete chat Smoke title")
    delete.click()
    page.get_by_role("dialog").get_by_role("button", name="Delete chat").click()
    check("chat deleted", lambda: expect(delete).to_have_count(0))

    page.goto(f"{UI}/tools")
    check(
        "tools page lists glob",
        lambda: expect(page.get_by_text("glob", exact=True)).to_be_visible(),
    )
    check("no page errors", lambda: not errors)


def main() -> int:
    fake = ThreadingHTTPServer(("127.0.0.1", 8766), FakeOllama)
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    env = {
        **os.environ,
        "FORGE_HOME": str(home),
        "FORGEAI_CONFIG": str(home),
        "OLLAMA_BASE_URL": "http://127.0.0.1:8766",
        "LLM_PROVIDER": "ollama",
        "CORS_ORIGINS": UI,
        "API_KEY": KEY,
    }
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    api = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", "8765"],
        cwd=repo,
        env=env,
        **quiet,
    )
    ui = subprocess.Popen(
        ["node", "node_modules/next/dist/bin/next", "start", "-p", "3555", "-H", "127.0.0.1"],
        cwd=repo / "frontend",
        **quiet,
    )
    try:
        wait_for(f"{API}/health")
        wait_for(UI)
        client = httpx.Client(base_url=API, headers={"X-API-Key": KEY} if KEY else {})
        created = client.post("/sessions", json={"project_root": str(project)})
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                channel=os.environ.get("SMOKE_CHANNEL"), headless=True
            )
            page = browser.new_page(viewport={"width": 1500, "height": 950})
            try:
                run_checks(client, created.json()["session_id"], page)
            finally:
                browser.close()
    finally:
        api.terminate()
        ui.terminate()
        fake.shutdown()
        print("\n".join(results))
    return 0 if results and not any(line.startswith("FAIL") for line in results) else 1


if __name__ == "__main__":
    sys.exit(main())
