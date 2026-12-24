"""Deterministic provider for tests, offline development, and the demo."""

from collections.abc import Sequence
from datetime import UTC, datetime
from time import perf_counter
from typing import Any, TypeVar
from uuid import uuid4

from pydantic import BaseModel

from llm.base import LLMExecutionMetadata, LLMResult
from llm.exceptions import LLMErrorCategory, LLMExecutionError

SchemaT = TypeVar("SchemaT", bound=BaseModel)


class MockLLMProvider:
    provider_name = "mock"
    model_name = "deterministic-mock"

    def generate(
        self,
        messages: Sequence[Any],
        *,
        agent_name: str,
        response_schema: type[SchemaT] | None = None,
        mock_response: Any = None,
    ) -> LLMResult:
        del messages  # Mock responses are supplied by deterministic domain logic.
        started_at = datetime.now(UTC)
        started = perf_counter()
        if response_schema is not None:
            if mock_response is None:
                raise LLMExecutionError(LLMErrorCategory.MALFORMED_RESPONSE)
            try:
                content = response_schema.model_validate(mock_response)
            except Exception as exc:
                raise LLMExecutionError(LLMErrorCategory.MALFORMED_RESPONSE) from exc
        else:
            content = mock_response if mock_response is not None else "Deterministic mock response."
        metadata = LLMExecutionMetadata(
            provider=self.provider_name,
            model=self.model_name,
            agent_name=agent_name,
            request_id=f"mock-{uuid4()}",
            started_at=started_at,
            duration_seconds=perf_counter() - started,
            # Mock execution has no actual token accounting.
        )
        return LLMResult(content=content, metadata=metadata)
