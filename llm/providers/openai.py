"""Optional OpenAI provider adapter using the shared compatible-client layer."""

from typing import Any

from llm.exceptions import LLMErrorCategory, LLMExecutionError
from llm.providers.langchain_compatible import LangChainCompatibleProvider


class OpenAIProvider(LangChainCompatibleProvider):
    @classmethod
    def from_settings(cls, settings: Any) -> "OpenAIProvider":
        model_name = (settings.openai_model or settings.model_name).strip()
        try:
            from langchain_openai import ChatOpenAI

            client = ChatOpenAI(
                model=model_name,
                api_key=settings.openai_api_key.get_secret_value(),
                base_url=str(settings.openai_base_url) if settings.openai_base_url else None,
                temperature=settings.llm_temperature,
                max_tokens=settings.llm_max_tokens,
                timeout=settings.llm_timeout_seconds,
                max_retries=0,
            )
        except Exception:
            raise LLMExecutionError(LLMErrorCategory.CONFIGURATION) from None
        return cls(
            provider_name="openai",
            model_name=model_name,
            client=client,
            structured_output_method=settings.structured_output_method,
            max_retries=settings.llm_max_retries,
            max_prompt_tokens=settings.llm_max_prompt_tokens,
            max_reply_tokens=settings.llm_max_tokens,
            rate_limit_max_wait_seconds=settings.llm_rate_limit_max_wait_seconds,
            retry_base_seconds=settings.llm_retry_base_seconds,
            retry_max_seconds=settings.llm_retry_max_seconds,
        )
