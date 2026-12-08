from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import resolve_user_id
from app.core.config import settings
from app.runtime.permissions import ROLE_PERMISSIONS
from app.storage.db import storage

router = APIRouter()


class UserCreate(BaseModel):
    name: str = Field(..., min_length=1)
    role: str = "member"


@router.post("/users")
def create_user(request: UserCreate, user_id: str = Depends(resolve_user_id)):
    caller = storage.get_user(user_id)
    if not caller or caller["role"] not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Only an owner can create users")
    if request.role not in ROLE_PERMISSIONS:
        raise HTTPException(status_code=400, detail=f"Unknown role: {request.role}")
    return storage.create_user(name=request.name, role=request.role)


@router.get("/users")
def list_users():
    return {"users": storage.list_users()}


@router.get("/users/me")
def users_me(user_id: str = Depends(resolve_user_id)):
    user = storage.get_user(user_id) or storage.ensure_default_user()
    stats = storage.user_stats(user["user_id"])
    return {**user, "stats": stats, "dev_identity": settings.ALLOW_DEV_IDENTITY}


@router.get("/stats/me")
def stats_me(user_id: str = Depends(resolve_user_id)):
    return storage.user_stats(user_id)
