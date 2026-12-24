"""Central application settings loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, AnyHttpUrl, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings; secrets are read only from the environment."""

    model_config = SettingsConfigDict(
        env_prefix="AGENTOS_", env_file=".env", extra="ignore", populate_by_name=True
    )

    mock_mode: bool = True
    llm_provider: Literal["groq", "openai"] = Field(
        default="groq",
        validation_alias=AliasChoices("LLM_PROVIDER", "AGENTOS_LLM_PROVIDER"),
    )
    groq_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("GROQ_API_KEY", "AGENTOS_GROQ_API_KEY"),
    )
    groq_model: str = Field(
        default="",
        validation_alias=AliasChoices("GROQ_MODEL", "AGENTOS_GROQ_MODEL"),
    )
    groq_base_url: AnyHttpUrl = Field(
        default="https://api.groq.com/openai/v1",
        validation_alias=AliasChoices("GROQ_BASE_URL", "AGENTOS_GROQ_BASE_URL"),
    )
    research_provider: Literal["crossref"] = Field(
        default="crossref",
        validation_alias=AliasChoices("RESEARCH_PROVIDER", "AGENTOS_RESEARCH_PROVIDER"),
    )
    crossref_mailto: str = Field(
        default="",
        validation_alias=AliasChoices("CROSSREF_MAILTO", "AGENTOS_CROSSREF_MAILTO"),
    )
    research_timeout_seconds: float = Field(default=12.0, gt=0, le=60)
    # Keep the original model setting as a fallback for existing OpenAI configurations.
    model_name: str = "gpt-4o-mini"
    openai_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("OPENAI_API_KEY", "AGENTOS_OPENAI_API_KEY"),
    )
    openai_model: str | None = Field(
        default=None,
        validation_alias=AliasChoices("OPENAI_MODEL", "AGENTOS_OPENAI_MODEL"),
    )
    openai_base_url: AnyHttpUrl | None = Field(
        default=None,
        validation_alias=AliasChoices("OPENAI_BASE_URL", "AGENTOS_OPENAI_BASE_URL"),
    )
    # Reserved configuration for a future Gemini adapter; Phase 1 does not select Gemini.
    gemini_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("GEMINI_API_KEY", "AGENTOS_GEMINI_API_KEY"),
    )
    gemini_model: str = Field(
        default="",
        validation_alias=AliasChoices("GEMINI_MODEL", "AGENTOS_GEMINI_MODEL"),
    )
    llm_temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    llm_max_tokens: int = Field(default=2048, ge=1, le=100_000)
    llm_timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    llm_retry_base_seconds: float = Field(default=0.5, ge=0, le=10)
    llm_retry_max_seconds: float = Field(default=4.0, gt=0, le=30)
    structured_output_method: Literal["function_calling", "json_schema", "json_mode"] = (
        "function_calling"
    )
    log_level: str = "INFO"
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    max_retries: int = Field(default=2, ge=0, le=5)
    max_plan_tasks: int = Field(default=6, ge=1, le=20)
    tool_timeout_seconds: float = Field(default=10.0, gt=0, le=120)

    @model_validator(mode="after")
    def require_key_outside_mock(self) -> "Settings":
        if self.mock_mode:
            return self
        if self.llm_provider == "groq":
            if (
                not self.groq_api_key
                or self.groq_api_key.get_secret_value().strip().lower().startswith("your-")
            ):
                raise ValueError("GROQ_API_KEY is required when mock mode is disabled")
            if not self.groq_model.strip() or self.groq_model.strip().lower().startswith("your-"):
                raise ValueError(
                    "GROQ_MODEL must name the model selected and validated by the project owner"
                )
        else:
            if (
                not self.openai_api_key
                or self.openai_api_key.get_secret_value().strip().lower().startswith("your-")
            ):
                raise ValueError("OPENAI_API_KEY is required when mock mode is disabled")
            selected_model = (self.openai_model or self.model_name).strip()
            if not selected_model or selected_model.lower().startswith("your-"):
                raise ValueError("An OpenAI model must be selected when mock mode is disabled")
        if self.llm_retry_max_seconds < self.llm_retry_base_seconds:
            raise ValueError("LLM retry maximum delay must be at least the base delay")
        return self


@lru_cache
def get_settings() -> Settings:
    """Return cached settings for dependency injection."""
    return Settings()
