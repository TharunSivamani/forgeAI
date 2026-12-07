"""Application logger: console plus a rotating file under FORGE_HOME/logs."""

from __future__ import annotations

import logging
from contextvars import ContextVar
from logging.handlers import RotatingFileHandler

from app.core.config import settings

# Set per HTTP request so log lines from one request can be grouped.
request_id: ContextVar[str] = ContextVar("request_id", default="-")

_FORMAT = "%(asctime)s | %(levelname)s | %(request_id)s | %(message)s"


class _RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id.get()
        return True


console_handler = logging.StreamHandler()


def setup_logger() -> logging.Logger:
    log = logging.getLogger("forge-ai")
    if log.handlers:
        return log
    level = logging.getLevelName(settings.LOG_LEVEL.upper())
    log.setLevel(level if isinstance(level, int) else logging.INFO)
    log.propagate = False

    handlers: list[logging.Handler] = [console_handler]
    try:
        folder = settings.forge_home / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        handlers.append(
            RotatingFileHandler(
                folder / "forge.log",
                maxBytes=5_000_000,
                backupCount=3,
                encoding="utf-8",
                delay=True,
            )
        )
    except OSError:
        pass  # a read-only data folder must not stop the app

    for handler in handlers:
        handler.setFormatter(logging.Formatter(_FORMAT))
        handler.addFilter(_RequestIdFilter())
        log.addHandler(handler)
    return log


logger = setup_logger()
