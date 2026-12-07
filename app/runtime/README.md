# `app/runtime/`

Priority-0 runtime services that turn ForgeAI into an execution platform.

## Files

| File | Purpose |
|------|---------|
| `sandbox.py` | `SandboxManager` — local/Docker ephemeral command execution with strict mode |
| `events.py` | `EventBus` — publish/subscribe + bounded history (10k events max) |
| `permissions.py` | `PermissionEngine` — role → permission checks |
| `scheduler.py` | `ResourceScheduler` — CPU/memory/GPU leases |
| `recorder.py` | `ExecutionRecorder` — JSONL traces with log rotation (10MB, 5 backups) |

See also [docs/SANDBOXES.md](../../docs/SANDBOXES.md).

## Security Features

### Sandbox Strictness
- `SANDBOX_BACKEND=auto`: Falls back to local if Docker unavailable (logs warning)
- `SANDBOX_BACKEND=docker`: **Fails with error** if Docker unavailable (production recommended)
- `SANDBOX_BACKEND=local`: No isolation, commands run on host

### Bounded Data Structures
All runtime structures are bounded to prevent memory/disk leaks:
- `EventBus`: Max 10,000 events in history (oldest evicted)
- `MetricsRegistry`: Max 10,000 timing samples per metric
- `ExecutionRecorder`: 10MB log rotation with 5 backups

## Examples

```python
from app.runtime.sandbox import sandbox_manager

result = await sandbox_manager.execute(["python", "--version"], workdir=".")
```
