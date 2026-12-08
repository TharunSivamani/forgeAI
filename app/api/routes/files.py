from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.api.deps import get_owned_session, resolve_user_id
from app.core.config import settings
from app.storage.db import storage
from app.storage.paths import paths

router = APIRouter()


def _safe_filename(raw: str | None) -> str:
    """Reduce a client-supplied filename to a single path component."""
    name = (raw or "").replace("\\", "/").split("/")[-1]
    name = "".join(ch for ch in name if ch.isprintable() and ch not in '<>:"|?*').strip(" .")
    return name or f"upload-{paths.new_id()}"


def _free_filename(name: str, *folders: Path) -> str:
    """Add a numeric suffix so an upload never overwrites an existing file."""
    stem, suffix = Path(name).stem, Path(name).suffix
    candidate, counter = name, 1
    while any((folder / candidate).exists() for folder in folders):
        candidate = f"{stem}-{counter}{suffix}"
        counter += 1
    return candidate


@router.post("/sessions/{session_id}/upload", dependencies=[Depends(get_owned_session)])
async def upload_file(
    session_id: str,
    file: UploadFile = File(...),
    attach: bool = False,
    user_id: str = Depends(resolve_user_id),
):
    data = await file.read(settings.MAX_UPLOAD_BYTES + 1)
    if len(data) > settings.MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds the {settings.MAX_UPLOAD_BYTES} byte upload limit",
        )
    uploads = paths.uploads_path(user_id, session_id)
    workspace = paths.workspace_path(user_id, session_id)
    name = _free_filename(_safe_filename(file.filename), uploads, workspace)
    target = uploads / name
    target.write_bytes(data)
    # Also copy into workspace for agent access
    workspace_copy = workspace / name
    workspace_copy.write_bytes(data)
    # Message-scoped attaches are linked when the chat message is sent.
    if not attach:
        storage.add_message(
            session_id=session_id,
            user_id=user_id,
            role="system",
            content=f"Uploaded file: {target.name}",
            metadata={"upload": target.name, "bytes": len(data)},
        )
    return {
        "filename": target.name,
        "bytes": len(data),
        "path": str(target),
        "workspace_path": str(workspace_copy),
        "attach": attach,
    }


@router.get("/sessions/{session_id}/files", dependencies=[Depends(get_owned_session)])
def list_session_files(session_id: str, user_id: str = Depends(resolve_user_id)):

    def _list(folder: Path, kind: str):
        if not folder.exists():
            return []
        return [
            {
                "name": item.name,
                "kind": kind,
                "size": item.stat().st_size,
                "path": str(item),
            }
            for item in folder.iterdir()
            if item.is_file()
        ]

    return {
        "uploads": _list(paths.uploads_path(user_id, session_id), "upload"),
        "artifacts": _list(paths.artifacts_path(user_id, session_id), "artifact"),
        "workspace": _list(paths.workspace_path(user_id, session_id), "workspace"),
    }


@router.get(
    "/sessions/{session_id}/files/{kind}/{filename}", dependencies=[Depends(get_owned_session)]
)
def download_session_file(
    session_id: str,
    kind: str,
    filename: str,
    user_id: str = Depends(resolve_user_id),
):
    mapping = {
        "upload": paths.uploads_path(user_id, session_id),
        "artifact": paths.artifacts_path(user_id, session_id),
        "workspace": paths.workspace_path(user_id, session_id),
    }
    folder = mapping.get(kind)
    if folder is None:
        raise HTTPException(status_code=400, detail="Invalid kind")
    target = (folder / filename).resolve()
    if not target.is_relative_to(folder.resolve()) or not target.exists():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(target, filename=filename)


@router.delete(
    "/sessions/{session_id}/files/{kind}/{filename}", dependencies=[Depends(get_owned_session)]
)
def delete_session_file(
    session_id: str,
    kind: str,
    filename: str,
    user_id: str = Depends(resolve_user_id),
):
    result = storage.delete_session_file(
        user_id=user_id,
        session_id=session_id,
        kind=kind,
        filename=filename,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="File not found")
    return result


@router.get("/artifacts")
def list_artifacts(user_id: str = Depends(resolve_user_id)):
    """
    Cumulative uploads/artifacts/workspace files across the user's sessions,
    including artifacts retained after chats were deleted.
    """
    return {"artifacts": storage.list_user_files(user_id)}


@router.get("/retained-artifacts/{session_id}/{filename}")
def download_retained_artifact(
    session_id: str,
    filename: str,
    user_id: str = Depends(resolve_user_id),
):
    folder = paths.retained_artifacts_session_dir(user_id, session_id, create=False)
    name = Path(filename).name
    if name == "_meta.json":
        raise HTTPException(status_code=404, detail="File not found")
    target = (folder / name).resolve()
    if not target.is_relative_to(folder.resolve()) or not target.exists():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(target, filename=name)


@router.delete("/retained-artifacts/{session_id}/{filename}")
def delete_retained_artifact(
    session_id: str,
    filename: str,
    user_id: str = Depends(resolve_user_id),
):
    result = storage.delete_retained_artifact(
        user_id=user_id,
        session_id=session_id,
        filename=filename,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="File not found")
    return result
