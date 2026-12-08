from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.config import settings
from app.llm.catalog import model_catalog
from app.llm.profiles import (
    PROVIDERS,
    LLMProfile,
    default_base_url,
    env_api_key,
    fetch_models_detailed,
    profile_public,
    profile_store,
    resolve_llm_config,
    same_destination,
)

router = APIRouter()


class LLMProfileCreate(BaseModel):
    name: str = Field(..., min_length=1)
    provider: str = Field(..., min_length=1)
    base_url: str | None = None
    api_key: str | None = None
    model: str | None = None
    activate: bool = True


class LLMModelsRequest(BaseModel):
    provider: str = Field(..., min_length=1)
    base_url: str | None = None
    api_key: str | None = None
    profile: str | None = None


def _resolved_public(name: str | None = None) -> dict:
    resolved = resolve_llm_config(name)
    return {
        "profile": resolved.profile_name,
        "provider": resolved.provider,
        "model": resolved.model,
        "base_url": resolved.base_url,
    }


@router.get("/llm/providers")
def list_llm_providers():
    return {
        "providers": list(PROVIDERS),
        "defaults": {provider: default_base_url(provider) for provider in PROVIDERS},
    }


@router.get("/llm/profiles")
async def list_llm_profiles():
    active = profile_store.get_active_name()
    return {
        "active": active,
        "resolved": _resolved_public(),
        "profiles": [profile_public(item) for item in profile_store.list_profiles()],
    }


@router.post("/llm/profiles")
async def create_llm_profile(request: LLMProfileCreate):
    try:
        profile = LLMProfile(
            name=request.name,
            provider=request.provider,
            base_url=request.base_url or default_base_url(request.provider),
            api_key=request.api_key,
            model=request.model,
        )
        saved = profile_store.upsert_profile(profile, activate=request.activate)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return profile_public(saved)


@router.post("/llm/profiles/{name}/activate")
async def activate_llm_profile(name: str):
    try:
        profile_store.set_active(name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"active": name, "resolved": _resolved_public(name)}


@router.delete("/llm/profiles/{name}")
async def delete_llm_profile(name: str):
    if not profile_store.delete_profile(name):
        raise HTTPException(status_code=404, detail="Profile not found")
    return {"deleted": True, "name": name, "active": profile_store.get_active_name()}


@router.post("/llm/models")
async def list_llm_models(request: LLMModelsRequest):
    """
    Autofetch models for a provider URL (setup wizard) or an existing profile name.
    Works with LiteLLM / OpenAI-compatible proxies that expose GET /v1/models.
    """
    provider = request.provider
    base_url = request.base_url
    api_key = request.api_key
    if request.profile:
        profile = profile_store.get_profile(request.profile)
        if not profile:
            raise HTTPException(status_code=404, detail="Profile not found")
        provider = profile.provider
        base_url = base_url or profile.base_url
        saved_url = profile.base_url or default_base_url(provider)
        if not api_key and same_destination(base_url or saved_url, saved_url):
            api_key = profile.api_key
    # A blank key means "use the one from the environment" for the provider's own server.
    api_key = api_key or env_api_key(provider, base_url or default_base_url(provider))
    models, error = await fetch_models_detailed(
        provider=provider,
        base_url=base_url,
        api_key=api_key,
    )
    return {
        "provider": provider.lower().strip(),
        "base_url": (base_url or default_base_url(provider) or "").rstrip("/") or None,
        "models": models,
        "count": len(models),
        "error": error,
    }


@router.get("/llm/models")
async def get_llm_models(profile: str | None = None, refresh: bool = False):
    """
    Cached model list with details (owner, context window, tool support) for a saved
    profile, or the active one. `refresh=true` re-fetches now.
    """
    if profile and not profile_store.get_profile(profile):
        raise HTTPException(status_code=404, detail="Profile not found")
    resolved = resolve_llm_config(profile)
    result = await model_catalog.get(
        resolved.provider, resolved.base_url, resolved.api_key, refresh=refresh
    )
    return {
        "profile": resolved.profile_name,
        # Profiles may store "azure/<id>"; the list uses the bare id.
        "current_model": resolved.model.removeprefix("azure/") if resolved.model else None,
        "ttl_seconds": settings.MODEL_LIST_TTL_SECONDS,
        **result.to_dict(),
    }
