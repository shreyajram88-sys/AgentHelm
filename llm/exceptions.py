"""Sanitized provider failure categories and public-safe messages."""

from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from llm.base import LLMExecutionMetadata


class LLMErrorCategory(StrEnum):
    CONFIGURATION = "configuration"
    AUTHENTICATION = "authentication"
    INVALID_MODEL = "invalid_model"
    RATE_LIMIT = "rate_limit"
    CONNECTION = "connection"
    TIMEOUT = "timeout"
    TOKEN_LIMIT = "token_limit"
    MALFORMED_RESPONSE = "malformed_response"
    PROVIDER = "provider"


SAFE_MESSAGES = {
    LLMErrorCategory.CONFIGURATION: "LLM provider configuration is invalid.",
    LLMErrorCategory.AUTHENTICATION: "LLM authentication failed; check provider credentials.",
    LLMErrorCategory.INVALID_MODEL: "The selected model is unavailable for this provider.",
    LLMErrorCategory.RATE_LIMIT: "The LLM provider rate limit was reached.",
    LLMErrorCategory.CONNECTION: "Unable to connect to the LLM provider.",
    LLMErrorCategory.TIMEOUT: "The LLM provider request timed out.",
    LLMErrorCategory.TOKEN_LIMIT: "The request exceeded the selected model's token limit.",
    LLMErrorCategory.MALFORMED_RESPONSE: "The LLM response did not match the required format.",
    LLMErrorCategory.PROVIDER: "The LLM provider request failed.",
}


class LLMExecutionError(RuntimeError):
    """A sanitized provider error that never embeds raw prompts, keys, or SDK text."""

    def __init__(
        self,
        category: LLMErrorCategory,
        *,
        retryable: bool = False,
        metadata: "LLMExecutionMetadata | None" = None,
        provider_code: str | None = None,
    ) -> None:
        self.category = category
        self.retryable = retryable
        self.metadata = metadata
        self.provider_code = provider_code
        super().__init__(SAFE_MESSAGES[category])

    @property
    def safe_message(self) -> str:
        return SAFE_MESSAGES[self.category]
