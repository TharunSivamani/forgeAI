from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.middleware import RequestIdMiddleware
from app.api.routes import files, llm, project, sessions, system, users
from app.core.config import settings
from app.observability.metrics import metrics
from app.security.auth import require_api_key
from app.storage.db import storage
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

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(RequestIdMiddleware)

for module in (system, llm, users, sessions, project, files):
    app.include_router(module.router)
