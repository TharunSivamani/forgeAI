from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.middleware import BodyLimitMiddleware, RequestIdMiddleware
from app.api.routes import files, llm, project, sessions, system, users
from app.core.config import settings
from app.core.logger import logger
from app.llm.catalog import model_catalog
from app.llm.profiles import resolve_llm_config
from app.observability.metrics import metrics
from app.runtime.sandbox import sandbox_manager
from app.security.auth import require_api_key
from app.storage.db import storage
from app.storage.paths import InvalidId
from app.tools.loader import load_plugins

load_plugins()


def log_configuration() -> None:
    status = sandbox_manager.get_backend_status()
    llm = resolve_llm_config()
    logger.info(
        "ForgeAI %s | sandbox=%s (configured %s) | api_key=%s | data=%s | config=%s | llm=%s/%s",
        settings.APP_VERSION,
        status["effective"] or "unavailable",
        status["configured"],
        "required" if settings.get_api_key() else "off",
        settings.forge_home,
        settings.forgeai_config_home,
        llm.provider,
        llm.model,
    )
    if status["effective"] == "local" and sandbox_manager.local_exec_allowed:
        logger.warning("Model-written code runs on this machine with NO isolation.")
    if settings.ALLOW_DEV_IDENTITY:
        logger.warning("ALLOW_DEV_IDENTITY is on: any caller can act as any user.")
    if os.environ.get("WEB_CONCURRENCY", "1") not in {"", "1"}:
        logger.warning("Run one worker only: chat streams and cancel are held in memory.")


@asynccontextmanager
async def lifespan(_: FastAPI):
    storage.ensure_default_user()
    log_configuration()
    metrics.incr("app.startup")
    storage.audit("startup", {"version": settings.APP_VERSION, "home": str(settings.forge_home)})
    # Fill the model list in the background so the first page load already has it.
    warmup = asyncio.create_task(model_catalog.warm()) if settings.MODEL_LIST_WARMUP else None
    yield
    if warmup:
        warmup.cancel()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    dependencies=[Depends(require_api_key)],
    lifespan=lifespan,
)

# Room for the multipart framing around the largest allowed upload.
app.add_middleware(BodyLimitMiddleware, max_bytes=settings.MAX_UPLOAD_BYTES + 1_000_000)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(RequestIdMiddleware)


@app.exception_handler(InvalidId)
async def invalid_id_handler(_: Request, exc: InvalidId):
    return JSONResponse({"detail": str(exc)}, status_code=400)


for module in (system, llm, users, sessions, project, files):
    app.include_router(module.router)
