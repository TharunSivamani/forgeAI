"""
Application configuration with secure secret handling.

FIX: API keys are now typed as SecretStr to prevent accidental logging/exposure.
Use .get_secret_value() when you need the actual string value.
"""

from pathlib import Path
from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app import __version__


class Settings(BaseSettings):
    # Ignore unknown keys so an older .env does not stop the app from starting.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    APP_NAME: str = "ForgeAI"
    APP_VERSION: str = __version__

    HOST: str = "127.0.0.1"
    PORT: int = 8000

    FORGE_HOME: str = "./data"
    # Durable user config (profiles, secrets) — survives venv wipes. Like ~/.claude.
    FORGEAI_CONFIG: str | None = None
    DEFAULT_USER_ID: str = "local"
    DEFAULT_USER_NAME: str = "Local User"
    DEFAULT_ROLE: str = "owner"
    # Trust the X-Forge-User header. Development only: it is not authentication.
    ALLOW_DEV_IDENTITY: bool = False

    LOG_LEVEL: str = "INFO"

    # API Keys - typed as SecretStr to prevent accidental logging
    OPENAI_API_KEY: SecretStr | None = None
    ANTHROPIC_API_KEY: SecretStr | None = None
    AZURE_API_KEY: SecretStr | None = None  # Azure OpenAI
    API_KEY: SecretStr | None = None  # Server API key for auth

    MODEL_NAME: str = "qwen3-vl:2b-thinking"

    TERMINAL_TIMEOUT_SECONDS: int = 30
    TERMINAL_ALLOWLIST: str = (
        "dir,ls,echo,type,cat,pwd,cd,whoami,python,python3,py,pip,pip3,"
        "mkdir,rm,rmdir,del,copy,cp,mv,move,git,pytest,node,npm,npx"
    )

    BROWSER_TIMEOUT_SECONDS: int = 30
    BROWSER_MAX_TEXT_CHARS: int = 8000
    # Allow the browser tool to reach localhost / private-network addresses.
    BROWSER_ALLOW_PRIVATE: bool = False

    LLM_PROVIDER: str = "ollama"
    LLM_FALLBACK_PROVIDERS: str = ""
    LLM_TIMEOUT_SECONDS: float = 300.0
    LLM_MAX_RETRIES: int = 2
    # Output cap per reply (Anthropic requires one).
    LLM_MAX_TOKENS: int = 8192
    # How long a fetched model list is served before a background refresh.
    MODEL_LIST_TTL_SECONDS: int = 600
    # Fetch the active profile's model list when the API server starts.
    MODEL_LIST_WARMUP: bool = True
    # Context window shown in the CLI when the provider does not report one.
    LLM_CONTEXT_WINDOW: int | None = None
    # USD per million tokens. Cost is only shown when both are set.
    LLM_PRICE_INPUT_PER_MTOK: float | None = None
    LLM_PRICE_OUTPUT_PER_MTOK: float | None = None
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_THINK: bool = True
    VLLM_BASE_URL: str = "http://localhost:8001/v1"
    # Azure OpenAI-compatible endpoint.
    AZURE_API_BASE: str | None = None
    AZURE_API_VERSION: str = "2024-02-01"

    SANDBOX_BACKEND: Literal["auto", "local", "docker"] = "auto"
    # May terminal/python run on this machine without Docker?
    # Unset: yes from the CLI, no from the API server.
    ALLOW_LOCAL_EXEC: bool | None = None
    # Extra environment variables that sandboxed commands may see (comma-separated).
    SANDBOX_ENV_PASSTHROUGH: str = ""
    SANDBOX_CPU_LIMIT: float = 1.0
    SANDBOX_MEMORY_MB: int = 512
    SANDBOX_TIMEOUT_SECONDS: int = 30
    SANDBOX_MAX_OUTPUT_BYTES: int = 1_000_000  # per stream; the middle is dropped
    SANDBOX_NETWORK: bool = False
    DOCKER_IMAGE: str = "python:3.11-slim"
    SANDBOX_FOR_TERMINAL: bool = True
    SANDBOX_FOR_PYTHON_SCRIPTS: bool = True

    # Optional default project when CLI/API omit an explicit path (empty = none).
    DEFAULT_PROJECT_ROOT: str | None = None
    # Folder `forgeai ui` was started from; new web chats open there (this machine only).
    LAUNCH_DIR: str | None = None

    MAX_UPLOAD_BYTES: int = 25 * 1024 * 1024
    MAX_WRITE_BYTES: int = 5 * 1024 * 1024  # largest file a tool may write
    # Only the most recent images are sent back to the model.
    IMAGE_HISTORY_LIMIT: int = 4
    CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"

    AGENT_MAX_STEPS: int = 12
    # ask: pause for the user before a tool changes files. auto: never ask. deny: never allow.
    APPROVAL_MODE: Literal["ask", "auto", "deny"] = "ask"
    # How long a waiting approval lasts before it counts as declined.
    APPROVAL_TIMEOUT_SECONDS: int = 300
    # Approximate history budget; the oldest turns are left out beyond it.
    MAX_HISTORY_TOKENS: int = 60_000

    @field_validator("APPROVAL_MODE", mode="before")
    @classmethod
    def _normalize_approval_mode(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("SANDBOX_BACKEND", mode="before")
    @classmethod
    def _normalize_backend(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @property
    def sandbox_env_passthrough(self) -> set[str]:
        return {item.strip() for item in self.SANDBOX_ENV_PASSTHROUGH.split(",") if item.strip()}

    # Helper methods to safely get secret values
    def get_openai_api_key(self) -> str | None:
        """Get OpenAI API key value, or None if not set."""
        return self.OPENAI_API_KEY.get_secret_value() if self.OPENAI_API_KEY else None

    def get_anthropic_api_key(self) -> str | None:
        """Get Anthropic API key value, or None if not set."""
        return self.ANTHROPIC_API_KEY.get_secret_value() if self.ANTHROPIC_API_KEY else None

    def get_azure_api_key(self) -> str | None:
        """Get Azure API key value, or None if not set."""
        return self.AZURE_API_KEY.get_secret_value() if self.AZURE_API_KEY else None

    def get_api_key(self) -> str | None:
        """Get server API key value, or None if not set."""
        return self.API_KEY.get_secret_value() if self.API_KEY else None

    def estimate_cost(self, prompt_tokens: int, completion_tokens: int) -> float | None:
        """Estimated USD cost, or None when prices are not configured."""
        if self.LLM_PRICE_INPUT_PER_MTOK is None or self.LLM_PRICE_OUTPUT_PER_MTOK is None:
            return None
        return (
            prompt_tokens * self.LLM_PRICE_INPUT_PER_MTOK
            + completion_tokens * self.LLM_PRICE_OUTPUT_PER_MTOK
        ) / 1_000_000

    @property
    def forge_home(self) -> Path:
        path = Path(self.FORGE_HOME).resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def forgeai_config_home(self) -> Path:
        """
        User-level ForgeAI home (Claude/Hermes-style).

        Default: ~/.forgeai  (Windows: %USERPROFILE%\\.forgeai)
        Override: FORGEAI_CONFIG env / settings.
        """
        if self.FORGEAI_CONFIG:
            path = Path(self.FORGEAI_CONFIG).expanduser().resolve()
        else:
            path = Path.home() / ".forgeai"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def database_path(self) -> Path:
        return self.forge_home / "forge.db"

    @property
    def terminal_allowlist(self) -> set[str]:
        return {item.strip().lower() for item in self.TERMINAL_ALLOWLIST.split(",") if item.strip()}

    @property
    def llm_fallback_providers(self) -> list[str]:
        return [
            item.strip().lower() for item in self.LLM_FALLBACK_PROVIDERS.split(",") if item.strip()
        ]

    @property
    def cors_origins(self) -> list[str]:
        return [item.strip() for item in self.CORS_ORIGINS.split(",") if item.strip()]


settings = Settings()
