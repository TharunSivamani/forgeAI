# Chat loop (product autonomy)

ForgeAI autonomy is **inside chat**, not a separate `/agent/autonomous` product flow.

```text
user message
  -> persist prompt
  -> LLM with tool schemas
  -> while tool_calls: execute -> persist tool result -> LLM again
  -> persist final assistant message
```

APIs:

- `POST /sessions/{id}/chat`
- `GET /sessions/{id}/stream`

CLI:

```bash
forge chat "list files and summarize"
```

## Behavior

- **Steps:** at most `AGENT_MAX_STEPS` model calls per turn.
- **One turn per chat:** a second request gets HTTP 409 until the first ends.
- **Cancel:** `POST /sessions/{id}/chat/cancel` stops after the current step.
  Every tool call still gets a stored result, so the history stays valid.
- **Retries:** transient provider errors are retried `LLM_MAX_RETRIES` times,
  but never after output has started streaming or after a read timeout.
- **Errors:** a failed model call stores a short message with
  `metadata.stopped = "llm_error"` and `metadata.error = {type, status}`.
  The full error is only written to the log.
- **History:** the oldest turns are left out beyond `MAX_HISTORY_TOKENS`;
  `/compact` replaces them with a summary.
- **Tool results:** long results are shortened to 8,000 characters in history.
- **Images:** only the most recent `IMAGE_HISTORY_LIMIT` images are sent again;
  older ones are mentioned by name.

