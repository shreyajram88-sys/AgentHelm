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


def test_settings_read_the_agenthelm_prefix(monkeypatch):
    monkeypatch.setenv("AGENTHELM_MAX_RETRIES", "4")
    assert Settings(_env_file=None).max_retries == 4


def test_settings_still_read_the_legacy_prefix(monkeypatch):
    monkeypatch.setenv("AGENTOS_MAX_RETRIES", "4")
    assert Settings(_env_file=None).max_retries == 4


def test_agenthelm_prefix_wins_over_legacy_prefix(monkeypatch):
    monkeypatch.setenv("AGENTOS_MAX_RETRIES", "4")
    monkeypatch.setenv("AGENTHELM_MAX_RETRIES", "1")
    monkeypatch.setenv("AGENTOS_GROQ_MODEL", "legacy-model")
    monkeypatch.setenv("AGENTHELM_GROQ_MODEL", "new-model")
    settings = Settings(_env_file=None)
    assert settings.max_retries == 1
    assert settings.groq_model == "new-model"


def test_env_file_accepts_both_prefixes(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("AGENTOS_MAX_RETRIES=4\nAGENTHELM_API_PORT=9000\n", encoding="utf-8")
    settings = Settings(_env_file=env_file)
    assert settings.max_retries == 4
    assert settings.api_port == 9000


def test_environment_overrides_env_file_across_prefixes(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("AGENTHELM_MAX_RETRIES=1\n", encoding="utf-8")
    monkeypatch.setenv("AGENTOS_MAX_RETRIES", "4")
    assert Settings(_env_file=env_file).max_retries == 4


def test_api_is_titled_agenthelm():
    from app.main import app

    assert app.title == "AgentHelm"
