# Contributing

## Set up

```bash
python -m venv venv
venv\Scripts\activate          # macOS/Linux: source venv/bin/activate
pip install -e ".[dev]"
playwright install chromium     # only for the browser tool
cd frontend && npm install
```

Run `forge doctor` to check the setup, and `forge ui` to start the API and web app.
Every setting is listed in [.env.example](.env.example).

## Before you push

```bash
pytest
ruff check app tests
ruff format app tests
cd frontend && npx tsc --noEmit && npm run build
```

`pre-commit install` runs the ruff checks on each commit.

## Layout

| Path | What is there |
|------|---------------|
| `app/agents/chat_loop.py` | The agent: the LLM calls tools until it gives a final answer |
| `app/api/` | FastAPI routers and shared dependencies |
| `app/cli/` | `forge` commands and the interactive prompt |
| `app/kernel/` | Runs a tool call: permissions, argument checks, recording |
| `app/llm/` | Providers, profiles, retries |
| `app/runtime/` | Sandbox, permissions, events |
| `app/storage/` | SQLite and files under `FORGE_HOME` |
| `app/tools/` | One package per tool, discovered automatically |
| `frontend/` | Next.js web app |

## Add a tool

```bash
forge new-tool weather
```

This creates `app/tools/weather/`. Edit the description, parameters and `execute()`.
The description is what the model reads to decide when to call it.

- Return `ToolResult(success=False, error=...)` for failures so the model can react.
- Resolve paths with `resolve_in_workspace()` so a tool cannot leave the project.
- `owner` and `admin` can run any tool. Other roles need the permission added in
  [app/runtime/permissions.py](app/runtime/permissions.py).

## Rules worth knowing

- Every stored tool call needs a stored result, or providers reject the history.
- The terminal allowlist is not a sandbox. Only Docker isolates commands.
