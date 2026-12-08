from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import get_owned_session, resolve_user_id
from app.storage.db import storage
from app.tools.files_common import SKIP_DIRS

router = APIRouter()

# One listing never returns more than this, so a huge folder cannot stall the UI.
MAX_TREE_ENTRIES = 2000


class ProjectRootRequest(BaseModel):
    path: str = Field(..., min_length=1)


def _project_root_for_session(session: dict) -> Path:
    raw = session.get("project_root")
    if not raw:
        raise HTTPException(status_code=400, detail="Session has no project_root")
    root = Path(raw).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise HTTPException(status_code=404, detail="Project root missing on disk")
    return root


def _resolve_under_project(root: Path, relative: str) -> Path:
    candidate = (root / (relative or ".")).resolve()
    if not candidate.is_relative_to(root):
        raise HTTPException(status_code=400, detail="Path escapes project root")
    return candidate


def _list_project_tree(
    root: Path, relative: str = ".", depth: int = 2, limit: int | None = None
) -> tuple[list[dict], bool]:
    """Entries under `relative`, folders first, plus whether the listing was cut at `limit`."""
    limit = MAX_TREE_ENTRIES if limit is None else limit
    base = _resolve_under_project(root, relative)
    if not base.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    if base.is_file():
        return [
            {
                "name": base.name,
                "path": str(base.relative_to(root)).replace("\\", "/"),
                "type": "file",
                "size": base.stat().st_size,
            }
        ], False

    entries: list[dict] = []
    truncated = False

    def walk(folder: Path, remaining: int) -> None:
        nonlocal truncated
        try:
            children = sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except PermissionError:
            return
        for child in children:
            if truncated:
                return
            if child.name in SKIP_DIRS or child.name.startswith("."):
                continue
            if len(entries) >= limit:
                truncated = True
                return
            rel = str(child.relative_to(root)).replace("\\", "/")
            if child.is_dir():
                entries.append({"name": child.name, "path": rel, "type": "dir"})
                if remaining > 0:
                    walk(child, remaining - 1)
            else:
                entries.append(
                    {
                        "name": child.name,
                        "path": rel,
                        "type": "file",
                        "size": child.stat().st_size,
                    }
                )

    walk(base, max(depth, 0))
    return entries, truncated


@router.put("/sessions/{session_id}/project")
def set_session_project(
    session_id: str,
    request: ProjectRootRequest,
    user_id: str = Depends(resolve_user_id),
):
    try:
        return storage.set_project_root(session_id, user_id, request.path)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/sessions/{session_id}/project")
def get_session_project(session_id: str, session: dict = Depends(get_owned_session)):
    root = session.get("project_root")
    return {
        "session_id": session_id,
        "project_root": root,
        "exists": bool(root and Path(root).exists()),
    }


@router.get("/sessions/{session_id}/project/tree")
def session_project_tree(
    session_id: str,
    path: str = ".",
    depth: int = 2,
    session: dict = Depends(get_owned_session),
):
    root = _project_root_for_session(session)
    entries, truncated = _list_project_tree(root, path, depth=min(max(depth, 0), 4))
    return {
        "session_id": session_id,
        "project_root": str(root),
        "path": path,
        "entries": entries,
        "truncated": truncated,
    }


@router.get("/sessions/{session_id}/project/file")
def session_project_file(
    path: str,
    session: dict = Depends(get_owned_session),
):
    root = _project_root_for_session(session)
    target = _resolve_under_project(root, path)
    if not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    if target.stat().st_size > 512_000:
        raise HTTPException(status_code=400, detail="File too large to preview")
    try:
        text = target.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="Binary file") from None
    return {
        "path": path,
        "content": text,
        "size": target.stat().st_size,
    }
