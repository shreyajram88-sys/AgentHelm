"""Central application settings loaded from environment variables."""

import re
from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, AnyHttpUrl, Field, SecretStr, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    EnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

ENV_PREFIX = "AGENTHELM_"
LEGACY_ENV_PREFIX = "AGENTOS_"  # Project name before the rename; still accepted.


def _env_names(name: str) -> AliasChoices:
    return AliasChoices(name, ENV_PREFIX + name, LEGACY_ENV_PREFIX + name)


class Settings(BaseSettings):
    """Runtime settings; secrets are read only from the environment."""

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX, env_file=".env", extra="ignore", populate_by_name=True
    )

    mock_mode: bool = True
    llm_provider: Literal["groq", "openai"] = Field(
        default="groq",
        validation_alias=_env_names("LLM_PROVIDER"),
    )
    groq_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=_env_names("GROQ_API_KEY"),
    )
    groq_model: str = Field(
        default="",
        validation_alias=_env_names("GROQ_MODEL"),
    )
    groq_base_url: AnyHttpUrl = Field(
        default="https://api.groq.com/openai/v1",
        validation_alias=_env_names("GROQ_BASE_URL"),
    )
    research_provider: Literal["crossref"] = Field(
        default="crossref",
        validation_alias=_env_names("RESEARCH_PROVIDER"),
    )
    crossref_mailto: str = Field(
        default="",
        validation_alias=_env_names("CROSSREF_MAILTO"),
    )
    research_timeout_seconds: float = Field(default=12.0, gt=0, le=60)
    # Keep the original model setting as a fallback for existing OpenAI configurations.
    model_name: str = "gpt-4o-mini"
    openai_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=_env_names("OPENAI_API_KEY"),
    )
    openai_model: str | None = Field(
        default=None,
        validation_alias=_env_names("OPENAI_MODEL"),
    )
    openai_base_url: AnyHttpUrl | None = Field(
        default=None,
        validation_alias=_env_names("OPENAI_BASE_URL"),
    )
    # Reserved configuration for a future Gemini adapter; Phase 1 does not select Gemini.
    gemini_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=_env_names("GEMINI_API_KEY"),
    )
    gemini_model: str = Field(
        default="",
        validation_alias=_env_names("GEMINI_MODEL"),
    )
    llm_temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    llm_max_tokens: int = Field(default=4096, ge=1, le=100_000)
    # With the reply limit, stays under a low provider limit of 8,000 tokens per minute.
    llm_max_prompt_tokens: int = Field(default=3500, ge=1000, le=100_000)
    # Sent only to models known to support it; reasoning counts towards the reply limit.
    llm_reasoning_effort: Literal["low", "medium", "high"] = "low"
    llm_timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    llm_retry_base_seconds: float = Field(default=0.5, ge=0, le=10)
    llm_retry_max_seconds: float = Field(default=4.0, gt=0, le=30)
    # Longest total time one call may wait for provider rate limits; 0 disables waiting.
    llm_rate_limit_max_wait_seconds: float = Field(default=90.0, ge=0, le=600)
    # Groq's published free-tier limit for gpt-oss-120b; requests are paced to it. 0 disables.
    groq_tokens_per_minute: int = Field(default=8000, ge=0)
    structured_output_method: Literal["function_calling", "json_schema", "json_mode"] = (
        "json_schema"
    )
    log_level: str = "INFO"
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    max_retries: int = Field(default=2, ge=0, le=5)
    # Limits for one live run, checked before every model request; 0 turns a limit off.
    max_llm_requests_per_run: int = Field(default=40, ge=0)
    max_run_tokens: int = Field(default=60_000, ge=0)
    max_run_seconds: float = Field(default=900, ge=0)
    # Live runs the server may start or resume per hour; 0 turns the limit off.
    max_live_runs_per_hour: int = Field(default=6, ge=0)
    # Runs of the public page per minute, for one visitor and for all; 0 turns a limit off.
    demo_runs_per_minute: int = Field(default=20, ge=0)
    demo_runs_per_minute_total: int = Field(default=120, ge=0)
    # A header in which the host writes each visitor's address, replacing whatever they sent.
    visitor_address_header: str = ""
    # Serve only the public page, without the task API; used by the Docker image.
    page_only: bool = False
    # Callers send this as X-API-Key. Live mode will not serve requests without one.
    access_key: SecretStr | None = None
    # Hold every finished answer until a person approves, edits or rejects it.
    require_approval: bool = False
    # Live runs are saved here after every step so they can be resumed; empty turns it off.
    run_store_dir: str = "runs"
    # Let visitors make their own accounts in the app.
    open_sign_up: bool = True
    # Mock runs a visitor may start before needing their own copy; 0 turns the limit off.
    free_runs: int = Field(default=2, ge=0)
    # The app screen keeps its accounts, run list and saved runs here.
    workspace_dir: str = "workspace"
    # A Postgres address, for hosts that lose their files; accounts and runs are kept in it.
    database_url: SecretStr | None = None
    # Emailed links for forgotten passwords need all three: a Brevo key, a sender address that
    # Brevo has verified, and this server's own address, which visitors must not choose.
    brevo_api_key: SecretStr | None = None
    email_from: str = ""
    public_url: str = ""
    # Mock runs on the app screen wait this long between steps, so they can be followed.
    mock_step_seconds: float = Field(default=0.6, ge=0, le=5)
    max_plan_tasks: int = Field(default=6, ge=1, le=20)
    tool_timeout_seconds: float = Field(default=10.0, gt=0, le=120)

    def database_address(self) -> str:
        return self.database_url.get_secret_value().strip() if self.database_url else ""

    def brevo_key(self) -> str:
        return self.brevo_api_key.get_secret_value().strip() if self.brevo_api_key else ""

    def can_email(self) -> bool:
        return bool(self.brevo_key() and self.email_from and self.public_url)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: DotEnvSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Read legacy names too, ranked just below the current names in the same source."""
        return (
            init_settings,
            env_settings,
            EnvSettingsSource(settings_cls, env_prefix=LEGACY_ENV_PREFIX),
            dotenv_settings,
            DotEnvSettingsSource(
                settings_cls,
                env_file=dotenv_settings.env_file,
                env_file_encoding=dotenv_settings.env_file_encoding,
                env_prefix=LEGACY_ENV_PREFIX,
            ),
            file_secret_settings,
        )

    @field_validator("email_from", "public_url")
    @classmethod
    def without_spaces(cls, value: str) -> str:
        return value.strip()

    @field_validator("public_url")
    @classmethod
    def public_url_is_whole(cls, value: str) -> str:
        value = value.rstrip("/")
        if value and not re.fullmatch(
            r"https://[^/\s]+|http://(localhost|127\.0\.0\.1)(:\d+)?", value
        ):
            raise ValueError("AGENTHELM_PUBLIC_URL must look like https://example.com")
        return value

    @field_validator("access_key")
    @classmethod
    def access_key_is_hard_to_guess(cls, value: SecretStr | None) -> SecretStr | None:
        key = value.get_secret_value().strip() if value else ""
        if key and len(key) < 16:
            raise ValueError("AGENTHELM_ACCESS_KEY must have at least 16 characters")
        return SecretStr(key) if key else None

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
