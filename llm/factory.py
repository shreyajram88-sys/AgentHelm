"""Central provider selection and initialization."""

from typing import Any

from llm.base import LLMProvider
from llm.exceptions import LLMErrorCategory, LLMExecutionError
from llm.providers.mock import MockLLMProvider


def create_llm_provider(settings: Any) -> LLMProvider:
    """Return the single provider instance shared by all agents in a workflow."""
    if settings.mock_mode:
        return MockLLMProvider()
    if settings.llm_provider == "groq":
        from llm.providers.groq import GroqProvider

        return GroqProvider.from_settings(settings)
    if settings.llm_provider == "openai":
        from llm.providers.openai import OpenAIProvider

        return OpenAIProvider.from_settings(settings)
    raise LLMExecutionError(LLMErrorCategory.CONFIGURATION)
