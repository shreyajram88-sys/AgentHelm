"""Groq provider adapter using Groq's OpenAI-compatible Chat Completions API."""

from typing import Any

from llm.exceptions import LLMErrorCategory, LLMExecutionError
from llm.providers.langchain_compatible import LangChainCompatibleProvider


class GroqProvider(LangChainCompatibleProvider):
    @classmethod
    def from_settings(cls, settings: Any) -> "GroqProvider":
        try:
            from langchain_openai import ChatOpenAI

            supports_effort = "gpt-oss" in settings.groq_model
            client = ChatOpenAI(
                model=settings.groq_model.strip(),
                api_key=settings.groq_api_key.get_secret_value(),
                base_url=str(settings.groq_base_url),
                temperature=settings.llm_temperature,
                max_tokens=settings.llm_max_tokens,
                timeout=settings.llm_timeout_seconds,
                max_retries=0,
                reasoning_effort=settings.llm_reasoning_effort if supports_effort else None,
            )
        except Exception:
            raise LLMExecutionError(LLMErrorCategory.CONFIGURATION) from None
        return cls(
            provider_name="groq",
            model_name=settings.groq_model.strip(),
            client=client,
            structured_output_method=settings.structured_output_method,
            max_retries=settings.llm_max_retries,
            max_prompt_tokens=settings.llm_max_prompt_tokens,
            max_reply_tokens=settings.llm_max_tokens,
            rate_limit_max_wait_seconds=settings.llm_rate_limit_max_wait_seconds,
            tokens_per_minute=settings.groq_tokens_per_minute,
            retry_base_seconds=settings.llm_retry_base_seconds,
            retry_max_seconds=settings.llm_retry_max_seconds,
        )
