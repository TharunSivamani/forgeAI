from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.api.deps import default_project_root, resolve_user_id
from app.core.config import settings
from app.observability.metrics import metrics
from app.runtime.sandbox import sandbox_manager
from app.security.auth import SESSION_COOKIE, session_token
from app.tools.loader import registry

router = APIRouter()


@router.get("/")
async def root():
    return {
        "message": "Welcome to ForgeAI!",
        "forge_home": str(settings.forge_home),
        "version": settings.APP_VERSION,
    }


@router.get("/health")
async def health():
    return {"status": "healthy", "version": settings.APP_VERSION}


@router.get("/system/defaults")
async def system_defaults(request: Request):
    """Values the UI pre-fills, such as the folder new chats open in."""
    return {"project_root": default_project_root(request)}


@router.post("/auth/session")
async def create_browser_session(request: Request, response: Response):
    """Set the cookie that lets the browser load streams, images and downloads."""
    key = settings.get_api_key()
    if key:
        response.set_cookie(
            SESSION_COOKIE,
            session_token(key),
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
        )
    return {"ok": True}


@router.post("/system/browse-folder")
async def browse_folder(user_id: str = Depends(resolve_user_id)):  # noqa: ARG001
    """
    Open a native OS folder picker on the machine running the API.
    Returns the absolute path, or cancelled=true if the user dismissed the dialog.
    """

    def _pick() -> str | None:
        try:
            import tkinter as tk
            from tkinter import filedialog
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                "Native folder picker unavailable (tkinter missing). "
                "Paste the folder path manually instead."
            ) from exc

        root = tk.Tk()
        root.withdraw()
        try:
            root.attributes("-topmost", True)
        except Exception:  # noqa: BLE001
            pass
        root.update()
        try:
            selected = filedialog.askdirectory(title="Select project folder", mustexist=True)
        finally:
            root.destroy()
        return selected or None

    try:
        selected = await asyncio.to_thread(_pick)
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=500,
            detail=f"Folder picker failed: {exc}",
        ) from exc

    if not selected:
        return {"cancelled": True, "path": None}

    path = Path(selected).expanduser().resolve()
    if not path.exists() or not path.is_dir():
        raise HTTPException(status_code=400, detail="Selected path is not a folder")
    return {"cancelled": False, "path": str(path)}


@router.get("/tools")
def list_tools():
    return {"tools": [item.model_dump() for item in registry.discover()]}


@router.get("/sandbox/status")
async def sandbox_status():
    status = await asyncio.to_thread(sandbox_manager.get_backend_status)
    return {
        "configured": settings.SANDBOX_BACKEND,
        "backend": status["effective"],
        "effective": status["effective"],
        "docker_available": status["docker_available"],
        "error": status["error"],
        "cpu_limit": settings.SANDBOX_CPU_LIMIT,
        "memory_mb": settings.SANDBOX_MEMORY_MB,
        "timeout_seconds": settings.SANDBOX_TIMEOUT_SECONDS,
        "network": settings.SANDBOX_NETWORK,
        "docker_image": settings.DOCKER_IMAGE,
        "active": sandbox_manager.list_active(),
        "forge_home": str(settings.forge_home),
    }


@router.get("/metrics")
def get_metrics():
    return metrics.snapshot()
