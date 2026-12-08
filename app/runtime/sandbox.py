"""
Sandbox execution manager with configurable backends.

SECURITY: When SANDBOX_BACKEND is set to 'docker' (not 'auto'), downgrade to
local execution is now a hard failure. This prevents silent security degradation
when Docker is expected but unavailable.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.core.config import settings
from app.core.logger import logger


class SandboxUnavailableError(Exception):
    """Raised when the requested sandbox backend is not available."""

    pass


@dataclass
class SandboxResult:
    success: bool
    stdout: str = ""
    stderr: str = ""
    exit_code: int = 0
    execution_time: float = 0.0
    sandbox_id: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    # Track if we downgraded from requested backend
    downgraded: bool = False
    original_backend: str | None = None


_DOCKER_CHECK_TTL_SECONDS = 30
_CMD_BUILTINS = {"cd", "copy", "del", "dir", "echo", "mkdir", "move", "rmdir", "type"}
_CMD_UNSAFE_CHARS = set('&|<>^%"\r\n')


def _adapt_argv_for_windows(argv: list[str]) -> list[str]:
    """
    Make cmd built-ins and .cmd/.bat shims (npm, npx) runnable on Windows.

    Both go through cmd.exe, which re-parses the command line, so arguments that
    cmd would interpret are refused.
    """
    if os.name != "nt" or not argv:
        return argv
    resolved = shutil.which(argv[0])
    if resolved is None and argv[0].lower() in _CMD_BUILTINS:
        prefix = ["cmd", "/d", "/c", argv[0]]
    elif resolved and resolved.lower().endswith((".cmd", ".bat")):
        prefix = ["cmd", "/d", "/c", "call", resolved]
    else:
        return argv
    for arg in argv[1:]:
        if _CMD_UNSAFE_CHARS.intersection(arg):
            raise PermissionError(
                f"Argument {arg!r} contains characters that cmd.exe would interpret."
            )
    return [*prefix, *argv[1:]]


# What a local command needs to work. Everything else, API keys included, is withheld.
_ENV_ALLOWED = {
    "ALLUSERSPROFILE", "APPDATA", "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)",
    "COMPUTERNAME", "COMSPEC", "HOME", "HOMEDRIVE", "HOMEPATH", "LANG", "LANGUAGE",
    "LOCALAPPDATA", "LOGNAME", "NUMBER_OF_PROCESSORS", "OS", "PATH", "PATHEXT",
    "PROCESSOR_ARCHITECTURE", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)",
    "PUBLIC", "SHELL", "SYSTEMDRIVE", "SYSTEMROOT", "TEMP", "TERM", "TMP", "TMPDIR",
    "TZ", "USER", "USERNAME", "USERPROFILE", "VIRTUAL_ENV", "WINDIR",
}  # fmt: skip


def child_environment(extra: dict[str, str] | None = None) -> dict[str, str]:
    passthrough = {name.upper() for name in settings.sandbox_env_passthrough}
    env = {
        name: value
        for name, value in os.environ.items()
        if name.upper() in _ENV_ALLOWED | passthrough or name.upper().startswith("LC_")
    }
    env.update(extra or {})
    return env


async def _read_capped(stream: asyncio.StreamReader, limit: int) -> bytes:
    """Drain a pipe, keeping only the start and end of what it produces."""
    half = max(limit // 2, 1)
    head, tail, dropped = bytearray(), bytearray(), 0
    while chunk := await stream.read(65536):
        room = half - len(head)
        head += chunk[:room]
        tail += chunk[room:]
        if len(tail) > half:
            dropped += len(tail) - half
            del tail[:-half]
    if dropped:
        head += f"\n[... {dropped} bytes omitted ...]\n".encode()
    return bytes(head + tail)


async def _communicate(process: asyncio.subprocess.Process) -> tuple[bytes, bytes]:
    """Like process.communicate(), without holding all of the output in memory."""
    limit = settings.SANDBOX_MAX_OUTPUT_BYTES
    stdout, stderr = await asyncio.gather(
        _read_capped(process.stdout, limit),
        _read_capped(process.stderr, limit),
    )
    await process.wait()
    return stdout, stderr


async def _kill_tree(process: asyncio.subprocess.Process) -> None:
    """Kill a process and its children, then reap it."""
    try:
        if os.name == "nt":
            killer = await asyncio.create_subprocess_exec(
                "taskkill",
                "/T",
                "/F",
                "/PID",
                str(process.pid),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await killer.wait()
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        process.kill()
    await _communicate(process)


class SandboxManager:
    """
    Ephemeral execution sandbox.

    Backends:
    - auto: docker when its daemon is reachable, else local (with warning)
    - local: subprocess with timeout (host env, project/workdir cwd)
    - docker: containerized run - FAILS if Docker unavailable (no silent downgrade)

    SECURITY NOTE:
    - 'auto' mode will warn but continue if Docker is unavailable
    - 'docker' mode will FAIL if Docker is unavailable (no silent downgrade)
    - This prevents deployments from silently losing sandbox protection
    """

    def __init__(self):
        self._active: dict[str, dict[str, Any]] = {}
        self._downgrade_warned: bool = False
        self._docker_check: tuple[float, bool] | None = None
        # The CLI turns this on: a person is at the keyboard on their own machine.
        self.local_exec_default = False

    @property
    def local_exec_allowed(self) -> bool:
        if settings.ALLOW_LOCAL_EXEC is None:
            return self.local_exec_default
        return settings.ALLOW_LOCAL_EXEC

    def require_isolation(self, backend: str) -> None:
        """Refuse to run model-written code directly on the host unless allowed."""
        if backend == "local" and not self.local_exec_allowed:
            raise PermissionError(
                "Running code without Docker is turned off for the API server. "
                "Start Docker, or set ALLOW_LOCAL_EXEC=true to run on this machine "
                "with no isolation."
            )

    def resolve_backend(self, strict: bool = False) -> str:
        """
        Resolve the effective backend to use.

        Args:
            strict: If True, raise SandboxUnavailableError instead of downgrading.
                   This is set automatically when SANDBOX_BACKEND='docker'.

        Returns:
            The backend name ('docker' or 'local')

        Raises:
            SandboxUnavailableError: If strict=True and Docker is unavailable.
        """
        configured = (settings.SANDBOX_BACKEND or "auto").lower().strip()

        if configured == "docker":
            if not self.docker_available():  # noqa: SIM102
                if strict or configured == "docker":
                    raise SandboxUnavailableError(
                        "SANDBOX_BACKEND is set to 'docker' but Docker is not available. "
                        "Either install and start Docker, set SANDBOX_BACKEND='auto' to allow fallback, "
                        "or set SANDBOX_BACKEND='local' if sandboxing is not required."
                    )
            return "docker"

        if configured == "auto":
            if self.docker_available():
                return "docker"
            # Log warning on first downgrade
            if not self._downgrade_warned:
                logger.warning(
                    "SANDBOX_BACKEND='auto' but Docker is not available. "
                    "Falling back to local (unsandboxed) execution. "
                    "For production deployments, set SANDBOX_BACKEND='docker' "
                    "to fail loudly when Docker is unavailable."
                )
                self._downgrade_warned = True
            return "local"

        return "local"

    def docker_available(self) -> bool:
        """True when the CLI exists and the daemon answers (cached briefly)."""
        now = time.monotonic()
        if self._docker_check and now - self._docker_check[0] < _DOCKER_CHECK_TTL_SECONDS:
            return self._docker_check[1]
        available = False
        if shutil.which("docker") is not None:
            try:
                available = (
                    subprocess.run(
                        ["docker", "info"],
                        capture_output=True,
                        timeout=5,
                        check=False,
                    ).returncode
                    == 0
                )
            except (OSError, subprocess.TimeoutExpired):
                available = False
        self._docker_check = (now, available)
        return available

    def get_backend_status(self) -> dict[str, Any]:
        """
        Get detailed status about sandbox backend configuration.
        Useful for health checks and debugging.
        """
        configured = (settings.SANDBOX_BACKEND or "auto").lower().strip()
        docker_ok = self.docker_available()

        try:
            effective = self.resolve_backend(strict=False)
            error = None
        except SandboxUnavailableError as e:
            effective = None
            error = str(e)

        return {
            "configured": configured,
            "effective": effective,
            "docker_available": docker_ok,
            "would_fail_strict": configured == "docker" and not docker_ok,
            "error": error,
        }

    async def execute(
        self,
        command: list[str] | str,
        *,
        workdir: str | Path | None = None,
        env: dict[str, str] | None = None,
        timeout: int | None = None,
        network: bool | None = None,
        mounts: dict[str, str] | None = None,
        strict: bool | None = None,
        backend: str | None = None,
    ) -> SandboxResult:
        """
        Execute a command in the configured sandbox backend.

        Args:
            command: Command to execute (string or argv list)
            workdir: Working directory for execution
            env: Additional environment variables
            timeout: Execution timeout in seconds
            network: Allow network access (Docker only)
            mounts: Additional volume mounts (Docker only)
            strict: If True, fail if Docker unavailable when SANDBOX_BACKEND='docker'.
                   Default: True when SANDBOX_BACKEND='docker', False otherwise.

        Returns:
            SandboxResult with execution output

        Raises:
            SandboxUnavailableError: If strict=True and requested backend unavailable.
        """
        sandbox_id = str(uuid4())
        timeout = timeout or settings.SANDBOX_TIMEOUT_SECONDS
        network = settings.SANDBOX_NETWORK if network is None else network
        workdir = Path(workdir or tempfile.mkdtemp(prefix="forge-sandbox-"))
        workdir.mkdir(parents=True, exist_ok=True)

        # Determine strictness: default to strict when explicitly configured for docker
        configured = (settings.SANDBOX_BACKEND or "auto").lower().strip()
        if strict is None:
            strict = configured == "docker"

        # This will raise SandboxUnavailableError if strict and Docker unavailable
        forced = backend is not None
        if backend is None:
            backend = await asyncio.to_thread(self.resolve_backend, strict)

        # Track if we downgraded
        downgraded = not forced and configured in ("docker", "auto") and backend == "local"

        self._active[sandbox_id] = {
            "started": time.time(),
            "workdir": str(workdir),
            "backend": backend,
            "configured": configured,
            "downgraded": downgraded,
        }

        try:
            if backend == "docker":
                result = await self._execute_docker(
                    sandbox_id=sandbox_id,
                    command=command,
                    workdir=workdir,
                    env=env or {},
                    timeout=timeout,
                    network=network,
                    mounts=mounts or {},
                )
            else:
                result = await self._execute_local(
                    sandbox_id=sandbox_id,
                    command=command,
                    workdir=workdir,
                    env=env or {},
                    timeout=timeout,
                )

            # Mark if execution was downgraded from requested backend
            if downgraded:
                result.downgraded = True
                result.original_backend = configured
                result.metadata["warning"] = (
                    "Execution ran in LOCAL mode (no sandbox isolation) "
                    f"because Docker was unavailable. Original config: {configured}"
                )

            return result
        finally:
            self._active.pop(sandbox_id, None)

    async def _execute_local(
        self,
        *,
        sandbox_id: str,
        command: list[str] | str,
        workdir: Path,
        env: dict[str, str],
        timeout: int,
    ) -> SandboxResult:
        start = time.perf_counter()
        merged_env = child_environment(env)

        # Own process group on POSIX so a timeout can kill children too.
        group = {} if os.name == "nt" else {"start_new_session": True}
        if isinstance(command, str):
            process = await asyncio.create_subprocess_shell(
                command,
                **group,
                cwd=str(workdir),
                env=merged_env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        else:
            process = await asyncio.create_subprocess_exec(
                *_adapt_argv_for_windows(command),
                **group,
                cwd=str(workdir),
                env=merged_env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

        try:
            stdout, stderr = await asyncio.wait_for(_communicate(process), timeout=timeout)
        except TimeoutError:
            await _kill_tree(process)
            return SandboxResult(
                success=False,
                stderr=f"Sandbox timed out after {timeout}s",
                exit_code=124,
                execution_time=time.perf_counter() - start,
                sandbox_id=sandbox_id,
            )

        return SandboxResult(
            success=process.returncode == 0,
            stdout=stdout.decode(errors="replace"),
            stderr=stderr.decode(errors="replace"),
            exit_code=process.returncode or 0,
            execution_time=time.perf_counter() - start,
            sandbox_id=sandbox_id,
            metadata={
                "backend": "local",
                "workdir": str(workdir),
                "cpu_limit": settings.SANDBOX_CPU_LIMIT,
            },
        )

    async def _execute_docker(
        self,
        *,
        sandbox_id: str,
        command: list[str] | str,
        workdir: Path,
        env: dict[str, str],
        timeout: int,
        network: bool,
        mounts: dict[str, str],
    ) -> SandboxResult:
        # SECURITY: No fallback here - caller must handle via resolve_backend()
        # This ensures strict mode works correctly
        if shutil.which("docker") is None:
            raise SandboxUnavailableError(
                "Docker backend was selected but Docker CLI is not available. "
                "This should not happen if resolve_backend() was called first."
            )

        cmd_parts = command if isinstance(command, list) else ["bash", "-lc", command]
        container = f"forge-{sandbox_id[:8]}"
        docker_cmd = [
            "docker",
            "run",
            "--rm",
            "--name",
            container,
            f"--cpus={settings.SANDBOX_CPU_LIMIT}",
            f"--memory={settings.SANDBOX_MEMORY_MB}m",
            "-v",
            f"{workdir.resolve()}:/workspace",
            "-w",
            "/workspace",
        ]
        if not network:
            docker_cmd.append("--network=none")
        for host_path, container_path in mounts.items():
            docker_cmd.extend(["-v", f"{Path(host_path).resolve()}:{container_path}"])
        for key, value in env.items():
            docker_cmd.extend(["-e", f"{key}={value}"])
        docker_cmd.append(settings.DOCKER_IMAGE)
        docker_cmd.extend(cmd_parts)

        start = time.perf_counter()
        process = await asyncio.create_subprocess_exec(
            *docker_cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(_communicate(process), timeout=timeout)
        except TimeoutError:
            # Killing the CLI client leaves the container running; stop it first.
            killer = await asyncio.create_subprocess_exec(
                "docker",
                "kill",
                container,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await killer.wait()
            process.kill()
            await _communicate(process)
            return SandboxResult(
                success=False,
                stderr=f"Docker sandbox timed out after {timeout}s",
                exit_code=124,
                execution_time=time.perf_counter() - start,
                sandbox_id=sandbox_id,
                metadata={"backend": "docker"},
            )

        return SandboxResult(
            success=process.returncode == 0,
            stdout=stdout.decode(errors="replace"),
            stderr=stderr.decode(errors="replace"),
            exit_code=process.returncode or 0,
            execution_time=time.perf_counter() - start,
            sandbox_id=sandbox_id,
            metadata={
                "backend": "docker",
                "image": settings.DOCKER_IMAGE,
                "memory_mb": settings.SANDBOX_MEMORY_MB,
                "workdir": str(workdir),
            },
        )

    def list_active(self) -> list[str]:
        return list(self._active.keys())


sandbox_manager = SandboxManager()
