from __future__ import annotations

import json
import re
import shutil
import threading
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.core.config import settings

_ID_PATTERN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,126}[A-Za-z0-9_-])?")


class InvalidId(ValueError):
    """A user or session id that cannot be used as a folder name."""


def safe_id(value: str) -> str:
    """Ids come from request headers and URLs, so they must not be able to form a path."""
    if not _ID_PATTERN.fullmatch(value or ""):
        raise InvalidId(f"Invalid id: {value!r}")
    return value


class ForgePaths:
    """
    Portable layout:

    FORGE_HOME (default ./data) — sessions, db, project-local runtime
    ~/.forgeai (FORGEAI_CONFIG) — durable LLM profiles + secrets (venv-safe)
    """

    def __init__(self, root: Path | None = None):
        self.root = Path(root or settings.forge_home).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "users").mkdir(exist_ok=True)
        (self.root / "export").mkdir(exist_ok=True)
        self._ensure_config_home()
        self._migrate_llm_from_forge_home()

    def _ensure_config_home(self) -> None:
        home = settings.forgeai_config_home
        (home / "llm").mkdir(parents=True, exist_ok=True)

    def _migrate_llm_from_forge_home(self) -> None:
        """One-shot: copy legacy data/llm/* into ~/.forgeai/llm if needed."""
        legacy = self.root / "llm"
        if not legacy.is_dir():
            return
        dest = self.llm_dir()
        for name in ("profiles.json", "secrets.json", "active.json"):
            src = legacy / name
            target = dest / name
            if src.exists() and not target.exists():
                shutil.copy2(src, target)

    @property
    def db_path(self) -> Path:
        return self.root / "forge.db"

    def config_home(self) -> Path:
        return settings.forgeai_config_home

    def llm_dir(self) -> Path:
        path = self.config_home() / "llm"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def llm_profiles_path(self) -> Path:
        return self.llm_dir() / "profiles.json"

    def llm_secrets_path(self) -> Path:
        """API keys only — never write these into profiles.json (Hermes-style split)."""
        return self.llm_dir() / "secrets.json"

    def llm_active_path(self) -> Path:
        return self.llm_dir() / "active.json"

    def cli_history_path(self) -> Path:
        path = self.config_home() / "history"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def user_dir(self, user_id: str) -> Path:
        path = self.root / "users" / safe_id(user_id)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def user_profile_path(self, user_id: str) -> Path:
        return self.user_dir(user_id) / "profile.json"

    def session_dir(self, user_id: str, session_id: str) -> Path:
        path = self.user_dir(user_id) / "sessions" / safe_id(session_id)
        for sub in ("uploads", "artifacts", "workspace"):
            (path / sub).mkdir(parents=True, exist_ok=True)
        return path

    def messages_path(self, user_id: str, session_id: str) -> Path:
        return self.session_dir(user_id, session_id) / "messages.jsonl"

    def meta_path(self, user_id: str, session_id: str) -> Path:
        return self.session_dir(user_id, session_id) / "meta.json"

    def workspace_path(self, user_id: str, session_id: str) -> Path:
        return self.session_dir(user_id, session_id) / "workspace"

    def uploads_path(self, user_id: str, session_id: str) -> Path:
        return self.session_dir(user_id, session_id) / "uploads"

    def artifacts_path(self, user_id: str, session_id: str) -> Path:
        return self.session_dir(user_id, session_id) / "artifacts"

    def retained_artifacts_dir(self, user_id: str) -> Path:
        """Survives session deletion when keep_artifacts=True."""
        path = self.user_dir(user_id) / "retained_artifacts"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def retained_artifacts_session_dir(
        self, user_id: str, session_id: str, *, create: bool = True
    ) -> Path:
        users = self.root / "users"
        path = users / safe_id(user_id) / "retained_artifacts" / safe_id(session_id)
        if create:
            path.mkdir(parents=True, exist_ok=True)
        return path

    # Request handlers run in a thread pool; a reader must not see a half-written file.
    lock = threading.RLock()

    def write_json(self, path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock:
            path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def read_json(self, path: Path, default: dict[str, Any] | None = None) -> dict[str, Any]:
        with self.lock:
            if not path.exists():
                return default or {}
            return json.loads(path.read_text(encoding="utf-8"))

    def append_jsonl(self, path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, default=str) + "\n")

    def read_jsonl(self, path: Path) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        rows: list[dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
        return rows

    def new_id(self) -> str:
        return str(uuid4())


paths = ForgePaths()
