"""Provider-neutral LLM request/response contract."""

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, Field

SchemaT = TypeVar("SchemaT", bound=BaseModel)


def json_object_in(text: str) -> dict[str, Any]:
    """Return the first JSON object in ``text``, ignoring anything around it."""
    start = text.find("{")
    if start < 0:
        raise ValueError("The reply contains no JSON object")
    return json.JSONDecoder().raw_decode(text, start)[0]


class LLMExecutionMetadata(BaseModel):
    """Safe operational metadata; it deliberately excludes prompts and credentials."""

    provider: str
    model: str
    agent_name: str
    request_id: str | None = None
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    duration_seconds: float = Field(default=0.0, ge=0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)
    retry_count: int = Field(default=0, ge=0)
    rate_limit_wait_seconds: float = Field(default=0.0, ge=0)
    status: str = "success"
    error_category: str | None = None
    provider_status: int | None = None
    provider_code: str | None = None
    error_type: str | None = None


class LLMResult(BaseModel):
    """Provider result paired with any usage and request metadata returned."""

    content: Any
    metadata: LLMExecutionMetadata


class LLMProvider(Protocol):
    """Common interface implemented by mock and remote chat providers."""

    provider_name: str
    model_name: str

    def generate(
        self,
        messages: Sequence[Any],
        *,
        agent_name: str,
        response_schema: type[SchemaT] | None = None,
        mock_response: Any = None,
    ) -> LLMResult:
        """Generate a response, optionally parsed into a Pydantic schema."""
