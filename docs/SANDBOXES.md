# Sandboxes (Hermes-aligned)

ForgeAI follows the Hermes pattern:

1. **`terminal`** runs shell commands on a backend (`auto` / `local` / `docker`)
2. **File edits** use dedicated tools (`read_file`, `write_file`, `patch`) where the LLM supplies content
3. **Code root** is the session `project_root` when set (opened folder / CLI cwd); otherwise the scratch folder under `FORGE_HOME/users/<user>/sessions/<id>/workspace`

## Backends

| Backend | Behavior |
|---------|----------|
| `auto` (default) | Docker when its daemon is reachable, else local |
| `local` | Commands run on the host inside the project folder, with **no isolation** |
| `docker` | `docker run --rm` with the project mounted at `/workspace`. Fails if Docker is unavailable |

Any other value stops the app at startup.

## Running without Docker

`ALLOW_LOCAL_EXEC` decides whether `terminal` and `python` scripts may run on the host:

| `ALLOW_LOCAL_EXEC` | CLI (`forge`) | API server and web UI |
|---|---|---|
| unset (default) | runs | refused |
| `true` | runs | runs |
| `false` | refused | refused |

Python's expression mode uses a restricted interpreter and always works.

Local commands get a minimal environment: system variables only, so API keys and
tokens in the server's environment are not visible. Add names to
`SANDBOX_ENV_PASSTHROUGH` if a tool needs them. This does **not** protect files:
a local command runs as you and can read anything you can, including
`~/.forgeai/llm/secrets.json`. Only Docker isolates.

### Docker in containers

The Compose API image has no Docker CLI, so code execution there is refused by
default. For sandboxed execution in a container, build an image with the Docker
CLI and mount the Docker socket. Mounting the socket gives that container control
of the host's Docker, so treat it as privileged.

### Sandbox image

The default `python:3.11-slim` has no `git`, `node` or `npm`. To use those inside Docker:

```bash
docker build -f docker/sandbox.Dockerfile -t forge-sandbox docker
# then set DOCKER_IMAGE=forge-sandbox
```

```bash
curl http://127.0.0.1:8000/sandbox/status
```

Do not use shell `echo`/`cat` for edits when `write_file`/`patch` exist — that is the Hermes/Claude Code convention.

## Security Notes

The terminal tool checks the executable against an allowlist and blocks shell operators (`;`, `&&`, `|`, etc.). This is not a security boundary: allowlisted interpreters (`python`, `node`, `npx`) can run any code. Use `SANDBOX_BACKEND=docker` for isolation.
