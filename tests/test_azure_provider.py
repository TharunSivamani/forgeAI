from openai import AsyncAzureOpenAI, AsyncOpenAI
from pydantic import SecretStr

from app.core.config import settings
from app.llm.factory import get_llm
from app.llm.openai_provider import AzureOpenAIProvider, OpenAIProvider
from app.llm.profiles import ResolvedLLMConfig


def _config(**kwargs) -> ResolvedLLMConfig:
    values = {
        "provider": "azure",
        "model": "azure/gpt-4o",
        "api_key": "k",
        "base_url": "https://example.test",
        "profile_name": None,
    }
    values.update(kwargs)
    return ResolvedLLMConfig(**values)


def test_azure_provider_uses_azure_client_and_strips_prefix():
    llm = get_llm(config=_config())
    assert isinstance(llm, AzureOpenAIProvider)
    assert llm.model == "gpt-4o"
    assert isinstance(llm.client, AsyncAzureOpenAI)


def test_azure_without_config_falls_back_to_openai(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", SecretStr("sk-test"))
    llm = get_llm(config=_config(api_key=None, base_url=None))
    assert type(llm) is OpenAIProvider
    assert llm.model == "gpt-4o"
    assert llm.api_key == "sk-test"
    assert isinstance(llm.client, AsyncOpenAI)
