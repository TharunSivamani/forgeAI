# Design limits

What ForgeAI assumes today. Change these deliberately, not by accident.

## One user, one machine

There are no per-user logins. Every API request acts as the local user.
`ALLOW_DEV_IDENTITY=true` lets the `X-Forge-User` header pick a user; it is for
development only, because any caller can claim any name.

## API key

`API_KEY` gates the whole API with one shared secret. It is not user identity.
The web UI needs it as `NEXT_PUBLIC_API_KEY`, which is compiled into the browser
bundle, so anyone who can load the UI can read it. Keep both on loopback. A shared
deployment needs a server-side proxy with real sessions.

For streams, images and downloads the API sets an HttpOnly cookie, so the key is
never put in a URL. Open the UI on the same host name as the API (both
`127.0.0.1`, or both `localhost`), or the browser will not send the cookie.

## One API process

Chat streams, cancellation, the busy-chat check, events and metrics live in
memory. Run a single worker. Scaling out needs a shared broker first.

## Code execution

See [SANDBOXES.md](SANDBOXES.md). Without Docker there is no isolation.

## Data retention

Chats, uploads and workspace files live under `FORGE_HOME`. Deleting a chat
removes its uploads and workspace; artifacts are kept unless asked otherwise.
Provider keys are stored unencrypted in `FORGEAI_CONFIG/llm/secrets.json`.
