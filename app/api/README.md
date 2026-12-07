# `app/api/`

FastAPI routers, mounted by [`app/main.py`](../main.py).

| File | Purpose |
|------|---------|
| `deps.py` | `resolve_user_id`, `get_owned_session` |
| `routes/system.py` | Health, tools, sandbox status, metrics, folder picker |
| `routes/llm.py` | LLM profiles and model listing |
| `routes/users.py` | Users and per-user stats |
| `routes/sessions.py` | Sessions, chat, streaming |
| `routes/project.py` | Project folder, file tree, file preview |
| `routes/files.py` | Uploads and artifacts |
