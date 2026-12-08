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
- **Approvals:** before `write_file`, `patch` or a `filesystem` write runs, the loop
  pauses and waits for an answer (`APPROVAL_MODE`, `APPROVAL_TIMEOUT_SECONDS`). A denial
  is stored as the tool result, so the model sees that nothing changed. A turn with no
  one to ask declines.
- **Stopped turns:** a turn you stop is closed. On the next message the model is not
  shown the stopped calls or the "Generation stopped." filler, and a request that got
  nowhere before the stop is left out whole. A request you denied and moved on from is
  left out the same way. All of it stays in the stored chat.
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

