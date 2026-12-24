import pytest
from pydantic import ValidationError

from app.config import Settings
from llm.factory import create_llm_provider


def test_mock_mode_imports_without_provider_credentials():
    settings = Settings(_env_file=None)
    assert settings.mock_mode is True
    assert settings.llm_provider == "groq"
    assert settings.groq_api_key is None
    provider = create_llm_provider(settings)
    assert provider.provider_name == "mock"
    assert provider.model_name == "deterministic-mock"


def test_groq_environment_configuration_and_client(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test-placeholder-key")
    monkeypatch.setenv("GROQ_MODEL", "owner-selected-model")
    monkeypatch.setenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1")

    settings = Settings(_env_file=None, mock_mode=False)
    provider = create_llm_provider(settings)

    assert settings.llm_provider == "groq"
    assert settings.groq_model == "owner-selected-model"
    assert str(settings.groq_base_url).rstrip("/") == "https://api.groq.com/openai/v1"
    assert provider.provider_name == "groq"
    assert provider.model_name == "owner-selected-model"
    assert str(provider.client.openai_api_base).rstrip("/") == "https://api.groq.com/openai/v1"
    assert provider.client.request_timeout == settings.llm_timeout_seconds
    assert provider.client.max_retries == 0


def test_non_mock_groq_requires_key_and_owner_selected_model():
    with pytest.raises(ValidationError, match="GROQ_API_KEY"):
        Settings(_env_file=None, mock_mode=False, llm_provider="groq", groq_model="selected")
    with pytest.raises(ValidationError, match="GROQ_MODEL"):
        Settings(
            _env_file=None,
            mock_mode=False,
            llm_provider="groq",
            groq_api_key="test-placeholder-key",
            groq_model="your-validated-groq-model",
        )


def test_openai_provider_compatibility_remains_available():
    settings = Settings(
        _env_file=None,
        mock_mode=False,
        llm_provider="openai",
        openai_api_key="test-placeholder-key",
    )
    provider = create_llm_provider(settings)
    assert provider.provider_name == "openai"
    assert provider.model_name == settings.model_name


def test_gemini_credentials_are_reserved_for_future_adapter(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-placeholder-key")
    monkeypatch.setenv("GEMINI_MODEL", "owner-selected-gemini-model")
    settings = Settings(_env_file=None, mock_mode=True)
    assert settings.gemini_api_key is not None
    assert settings.gemini_model == "owner-selected-gemini-model"


def test_unsupported_provider_is_rejected_by_settings():
    with pytest.raises(ValidationError, match="llm_provider"):
        Settings(_env_file=None, mock_mode=True, llm_provider="gemini")
