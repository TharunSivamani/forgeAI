# ForgeAI

A portable **agent workspace** for your own projects. Chat in a web app or in your terminal, and the model reads, searches, edits and runs code in your folder, **asking first before it changes any file**.

Every chat turn lets the model decide what to do next: if it wants tools it runs them, and when it is done it answers. There is no separate "agent mode" to switch on.

|  | Web UI | CLI |
|---|---|---|
| Start | `forgeai ui` | `forgeai` (or `forge`) |
| Best for | Browsing files, reviewing diffs, many chats | Working inside a terminal, scripting |
| Project folder | The folder you launched from, or any folder you pick | The current directory |
| Shared | Same chats, same LLM profiles, same tools and the same approvals | |

## Contents

- [Quick start](#quick-start)
- [Web UI](#web-ui)
- [CLI](#cli)
- [Approvals and safety](#approvals-and-safety)
- [LLM providers and profiles](#llm-providers-and-profiles)
- [Tools](#tools)
- [Configuration](#configuration)
- [How it stores data](#how-it-stores-data)
- [API](#api)
- [Docker](#docker)
- [Development](#development)
- [Docs](#docs)

## Quick start

You need **Python 3.11+** and **Node.js 18.18+** (the Docker image uses Node 22).

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .
playwright install chromium     # only for the browser tool

forge setup        # create an LLM profile (stored in ~/.forgeai)
forge doctor       # check the LLM, sandbox, browser and data folder
```

Then pick a surface:

```bash
forgeai ui         # API + web app, opens http://localhost:3000
forgeai            # interactive terminal chat in the current folder
```

`forgeai ui` runs `npm install` the first time and works on the folder you launched it from. Useful flags: `--no-browser`, `--api-port`, `--ui-port`, `--no-install`. To run the two halves yourself, use `uvicorn app.main:app --port 8000` and `cd frontend && npm run dev`.

No profile yet? ForgeAI also reads the provider settings in `.env` (see [`.env.example`](.env.example)), so you can start from environment variables instead.

## Web UI

[![Web UI demo: the diff for a patch waits for approval, with the Allow menu open](demo/forgeai-web-demo.jpg)](demo/forgeai-web-demo.mp4)

*68-second walkthrough: [watch the web demo](demo/forgeai-web-demo.mp4).*

The demo follows one chat from start to finish. The model runs the tests, finds the bug and proposes a patch for you to approve, then runs the tests again. It then shows a denied write, a stopped reply, and switching profiles.

**What you get**

- **Streaming chat** with a card for every tool call, and a context ring that shows how much of the model's window is used.
- **Automatic chat titles**, a sidebar with all your chats (each tagged with its folder), and search with <kbd>Ctrl</kbd>+<kbd>K</kbd>.
- **A model chip in the composer.** Search the provider's real model list, see context sizes and deprecation warnings, and pin a model to one chat. The list is cached and refreshed in the background; use **Refresh** to reload it.
- **A Settings menu** (bottom left) to switch the default LLM profile, open **Manage profiles**, browse artifacts, export a chat as JSON or clear all chats.
- **A project panel** with a VS Code-style file explorer, file preview and an **Activity** tab listing everything the model did.
- **Approvals.** A file change pauses on a card that shows the diff. **Allow** runs it once, the arrow next to it offers **Allow once** or **Allow for this chat**, and **Deny** blocks it.
- **Stop** a reply at any time with the button or <kbd>Esc</kbd>. A stopped turn is closed cleanly: the model is not shown the half-finished work, so your next message starts fresh.
- **Uploads.** Attach files and images with **+**.
- **Copy** on every message and **Retry** on every reply.

Other pages: **LLM profiles** (`/profiles`), **Tools** (`/tools`) and **Artifacts** (`/artifacts`).

## CLI

[![CLI demo: the approval prompt shows a diff and three choices](demo/forgeai-cli-demo.jpg)](demo/forgeai-cli-demo.mp4)

*85-second walkthrough: [watch the CLI demo](demo/forgeai-cli-demo.mp4).*

`forgeai` opens an interactive chat in the current folder. A status bar at the bottom always shows the model, context usage, turns and elapsed time. Type `/` to see the commands with live suggestions, and keep typing to filter them.

```bash
forgeai                        # interactive chat in this folder
forgeai chat -c                # continue the latest chat for this folder
forgeai chat --session ID      # resume a specific chat
forgeai chat --profile NAME    # use another profile for this run
forgeai chat "list the files"  # one-shot message
```

A one-shot message cannot answer an approval prompt, so writes are declined unless you pass `-y` / `--yes`. When you exit, ForgeAI prints a summary of the chat and the exact command to resume it.

**Slash commands**

| Command | What it does |
|---|---|
| `/help` | Show all commands |
| `/status` | Profile, model, timer and tokens |
| `/profile` | Switch the LLM profile (picker). `/profile new` creates one. Aliases: `/provider`, `/switch` |
| `/model` | Switch the model (picker with filter) |
| `/project` | Show or set the project root |
| `/clear` | Start a fresh chat and keep the profile. Alias: `/new` |
| `/sessions` | List recent chats |
| `/resume` | Continue an earlier chat (picker or id) |
| `/approvals` | Show or set when write tools ask first: `ask`, `auto` or `deny` (until you quit) |
| `/last` | Full arguments and output of the latest tool call (`/last 2` is the one before) |
| `/retry` | Redo the last turn (file changes are kept) |
| `/compact` | Summarize the history to free up context |
| `/cost` | Tokens and estimated cost for this chat |
| `/home` | Show the config folder |
| `/exit` | Quit. Alias: `/quit` |

<kbd>Esc</kbd> stops a reply. <kbd>Ctrl</kbd>+<kbd>C</kbd> twice exits.

**Subcommands**

| Command | What it does |
|---|---|
| `forge setup` | Create or update an LLM profile |
| `forge profile list \| use \| show \| delete \| models` | Manage profiles; `models` fetches the provider's model list |
| `forge doctor` | Check the LLM, sandbox, browser and data folder |
| `forge tools` | List the available tools |
| `forge new-tool NAME` | Scaffold a tool under `app/tools/` |
| `forge sessions` | List chats |
| `forge project` | Bind a chat to a project folder |
| `forge whoami` | Show the user, active profile and sandbox |
| `forge ui` | Launch the API and web app |

## Approvals and safety

By default, any tool that would **change a file** stops and asks first, in both the web UI and the CLI:

- `write_file`, `patch` and the write action of `filesystem` show a diff before they run.
- You can **allow once**, **allow for this chat** (that tool stops asking in that chat only), or **deny**.
- Closing the prompt, stopping the reply or not answering within `APPROVAL_TIMEOUT_SECONDS` counts as a denial.
- Runs with nobody to ask are declined: a one-shot `forge chat "..."` and API clients with no event stream. Pass `--yes` or set `APPROVAL_MODE=auto` to allow them.

Set `APPROVAL_MODE` to `ask` (default), `auto` (never ask) or `deny` (never allow). In the CLI, `/approvals` changes it until you quit.

> **Approvals are not a sandbox.** `terminal` and `python` do not ask yet. They are limited by their own rules instead.

- **Terminal allowlist:** only allowlisted programs run, and shell operators (`;`, `&&`, `||`, `|`, `$()`, backticks) are blocked. Allowlisted interpreters (`python`, `node`, `npx`, ...) can still run any code. Without Docker, that code runs on your machine.
- **Code execution:** without Docker, the CLI runs commands locally, and the API server refuses unless `ALLOW_LOCAL_EXEC=true`. `SANDBOX_BACKEND=docker` fails loudly if Docker is unavailable. See [docs/SANDBOXES.md](docs/SANDBOXES.md).
- **Safe expressions:** the calculator uses AST whitelisting (no `eval()`).
- **Secrets:** API keys are typed as `SecretStr` so they are not logged by accident, and are stored apart from the profile metadata.
- **Isolation:** sessions are isolated with `contextvars` for concurrent requests.
- **No logins yet:** every API request acts as the local user, and `API_KEY` is one shared secret. Keep the API and UI on loopback ([docs/LIMITS.md](docs/LIMITS.md)).

## LLM providers and profiles

A **profile** names a provider, a model and, if needed, a base URL and key. Profiles are shared by the CLI and the web UI. Create one with `forge setup`, `/profile new` or the **LLM profiles** page; switch with `forge profile use NAME`, `/profile` or the web Settings menu.

| Provider | Needs |
|---|---|
| `ollama` | A running Ollama (`OLLAMA_BASE_URL`, default `http://localhost:11434`) |
| `openai` | `OPENAI_API_KEY` |
| `anthropic` | `ANTHROPIC_API_KEY` |
| `azure` | `AZURE_API_BASE`, `AZURE_API_VERSION`, `AZURE_API_KEY` (uses the OpenAI credentials instead if Azure is not configured) |
| `vllm` | A vLLM server (`VLLM_BASE_URL`) |
| `openai_compatible`, `litellm` | A base URL and key for any OpenAI-compatible gateway, such as a LiteLLM proxy |

- **Precedence:** `--profile`, then the active profile, then the settings in `.env`.
- **Model lists:** ForgeAI asks the provider for its real model list at startup and caches it (`MODEL_LIST_TTL_SECONDS`). A stale list keeps being served while it refreshes. `forge profile models` fetches it on demand.
- **Context window:** read from the provider when it reports one; otherwise set `LLM_CONTEXT_WINDOW`.
- **Per-chat model:** the profile is global, but each chat can pin its own model. The pin is ignored if the active profile does not offer that model.
- **Fallbacks:** `LLM_FALLBACK_PROVIDERS` lists providers to try if the first one fails.

## Tools

Tools are discovered automatically from `app/tools/`. The runtime follows the Hermes pattern: file edits use dedicated tools that the model fills in, rather than shell heredocs.

| Tool | Purpose | Asks first |
|---|---|---|
| `read_file` | Read a file, with line numbers | |
| `glob` | Find files by name pattern | |
| `grep` | Search file contents with a regular expression | |
| `write_file` | Create or overwrite a file | Yes |
| `patch` | Replace an exact string in a file | Yes |
| `filesystem` | List, read or write files | Writes only |
| `terminal` | Run an allowlisted command in the project root | |
| `python` | Run Python (restricted for expressions, full for scripts) | |
| `calculator` | Safe math | |
| `search` | Search the web (DuckDuckGo) | |
| `browser` | Open, read or screenshot a page (Playwright) | |

Add your own with `forge new-tool NAME`; see [CONTRIBUTING.md](CONTRIBUTING.md).

## Configuration

Every setting is listed, with comments, in [`.env.example`](.env.example). The ones you will most likely change:

| Setting | Default | Meaning |
|---|---|---|
| `APPROVAL_MODE` | `ask` | `ask`, `auto` or `deny` for file changes |
| `SANDBOX_BACKEND` | `auto` | `auto`, `local` or `docker` |
| `ALLOW_LOCAL_EXEC` | unset | Let the API server run commands without Docker |
| `API_KEY` | empty | Require a shared secret for the API |
| `FORGE_HOME` | `./data` | Where chats and files live |
| `FORGEAI_CONFIG` | `~/.forgeai` | Where LLM profiles and keys live |

## How it stores data

- **Chats** (messages, uploads, artifacts, token usage) live under `FORGE_HOME`, `./data` by default.
- **LLM profiles and API keys** live under `FORGEAI_CONFIG`, `~/.forgeai` by default, so they survive a new virtual environment or a wiped `data/` folder. Keys are kept in a separate `secrets.json` with owner-only permissions.
- **Your project** is separate again: it is the folder you launched from or opened in the UI. It is never stored in `data/`.

See [docs/DATA.md](docs/DATA.md). Chats belong to a local user (`owner`, `member` or `viewer`, chosen with `forge --user`). The API only honours the `X-Forge-User` header when `ALLOW_DEV_IDENTITY=true`; that is not authentication.

Token usage is recorded per message when the provider returns it, and rolled up at `GET /stats/me` and `GET /sessions/{id}/stats`.

## API

Interactive docs for every route are at http://127.0.0.1:8000/docs while the API is running. The core flow:

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/sessions` | Create a chat |
| `POST` | `/sessions/{id}/chat` | Run a turn (the model calls tools until it answers) |
| `GET` | `/sessions/{id}/stream` | Server-sent events for tool and chat activity |
| `POST` | `/sessions/{id}/chat/cancel` | Stop the running turn |
| `POST` | `/sessions/{id}/approvals/{call_id}` | Allow or deny a waiting tool call (`allow`, `scope`, optional `feedback`) |

Profiles (`/llm/profiles`), models (`/llm/models`), project files, uploads, stats (`/stats/me`) and tools (`/tools`) are in the docs page.

## Docker

```bash
docker compose up --build
```

This starts the API on `127.0.0.1:8000` and the web app on `127.0.0.1:3000`, with `./data` mounted for chats and profiles. The image has no Docker of its own, so `terminal` and Python scripts are refused unless you set `ALLOW_LOCAL_EXEC=true`. They then run inside the container, which can read `./data`, including saved provider keys. Set `API_KEY` to require a shared secret. See [docs/SANDBOXES.md](docs/SANDBOXES.md).

## Development

```bash
pip install -e ".[dev]"
pytest                                        # backend tests
ruff check app tests && ruff format app tests

cd frontend && npm install
npm run lint && npm run typecheck && npm test
```

Tests cover the approvals flow, the chat loop and stop behavior, the model catalog, provider setup, and the security rules (calculator AST, terminal injection, context isolation, sandbox strictness). `pre-commit install` runs the ruff checks on each commit.

The demo videos in [`demo/`](demo) were recorded by the scripts in [`demo/scripts/`](demo/scripts). They drive the real app against a small sample project and scan every frame for text that must not appear (set `DEMO_FORBID`). Paths in them are placeholders you need to edit.

## Docs

- [CONTRIBUTING.md](CONTRIBUTING.md): setup, layout, adding a tool
- [docs/AUTONOMOUS.md](docs/AUTONOMOUS.md): how the chat loop works
- [docs/DATA.md](docs/DATA.md): data layout and secrets
- [docs/SANDBOXES.md](docs/SANDBOXES.md): terminal backends and Docker
- [docs/LIMITS.md](docs/LIMITS.md): design limits (identity, API key, single process)
- [.env.example](.env.example): every setting
