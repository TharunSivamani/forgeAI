from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.middleware import BodyLimitMiddleware, RequestIdMiddleware
from app.api.routes import files, llm, project, sessions, system, users
from app.core.config import settings
from app.observability.metrics import metrics
from app.security.auth import require_api_key
from app.storage.db import storage
from app.storage.paths import InvalidId
from app.tools.loader import load_plugins

load_plugins()


@asynccontextmanager
async def lifespan(_: FastAPI):
    storage.ensure_default_user()
    metrics.incr("app.startup")
    storage.audit("startup", {"version": settings.APP_VERSION, "home": str(settings.forge_home)})
    yield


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
