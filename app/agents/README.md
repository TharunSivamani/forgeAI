# `app/agents/`

## Files

| File | Purpose |
|------|---------|
| `chat_loop.py` | The agent: the LLM calls tools until it gives a final answer |
| `errors.py` | `ChatCancelled`, `ChatBusy` |

One turn runs per session at a time. Every tool call gets a stored result, even when it
fails or the turn is cancelled, so the history stays valid for the LLM provider.

See [docs/AUTONOMOUS.md](../../docs/AUTONOMOUS.md).
