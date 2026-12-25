import logging
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from app.logging_config import StructuredFormatter
from llm.exceptions import LLMErrorCategory, LLMExecutionError
from llm.factory import create_llm_provider
from llm.providers.langchain_compatible import LangChainCompatibleProvider
from llm.providers.mock import MockLLMProvider


class EchoSchema(BaseModel):
    text: str


class FakeMessage:
    content = "ok"
    id = "request-123"
    response_metadata = {"id": "request-123"}
    usage_metadata = {"input_tokens": 7, "output_tokens": 3, "total_tokens": 10}


def provider_for(client, *, retries=0):
    return LangChainCompatibleProvider(
        provider_name="test-provider",
        model_name="test-model",
        client=client,
        structured_output_method="function_calling",
        max_retries=retries,
        retry_base_seconds=0,
        retry_max_seconds=1,
    )


def test_mock_provider_validates_structured_response_without_token_claims():
    result = MockLLMProvider().generate(
        [],
        agent_name="test-agent",
        response_schema=EchoSchema,
        mock_response={"text": "deterministic"},
    )
    assert result.content.text == "deterministic"
    assert result.metadata.provider == "mock"
    assert result.metadata.input_tokens is None
    assert result.metadata.output_tokens is None
    assert result.metadata.total_tokens is None


def test_provider_extracts_available_usage_and_request_id():
    class Client:
        def invoke(self, messages):
            return FakeMessage()

    result = provider_for(Client()).generate([], agent_name="analysis")
    assert result.metadata.request_id == "request-123"
    assert result.metadata.input_tokens == 7
    assert result.metadata.output_tokens == 3
    assert result.metadata.total_tokens == 10


def test_provider_retries_only_transient_failures():
    class RateLimitError(Exception):
        status_code = 429

    class Client:
        calls = 0

        def invoke(self, messages):
            self.calls += 1
            if self.calls < 3:
                raise RateLimitError("details must not be logged")
            return FakeMessage()

    client = Client()
    result = provider_for(client, retries=2).generate([], agent_name="writing")
    assert client.calls == 3
    assert result.metadata.retry_count == 2
    assert result.metadata.status == "success"


def test_authentication_failure_is_safe_and_not_retried(caplog):
    class AuthenticationError(Exception):
        status_code = 401

    class Client:
        calls = 0

        def invoke(self, messages):
            self.calls += 1
            raise AuthenticationError("secret-value-must-not-appear")

    client = Client()
    with caplog.at_level(logging.ERROR):
        with pytest.raises(LLMExecutionError) as raised:
            provider_for(client, retries=3).generate([], agent_name="research")
    assert client.calls == 1
    assert raised.value.category == LLMErrorCategory.AUTHENTICATION
    assert "secret-value" not in str(raised.value)
    assert "secret-value" not in caplog.text
    assert raised.value.metadata.status == "error"


def test_timeout_is_classified_as_transient_and_retryable():
    from llm.providers.langchain_compatible import classify_provider_error

    category, retryable = classify_provider_error(TimeoutError("private transport detail"))
    assert category == LLMErrorCategory.TIMEOUT
    assert retryable is True


def test_invalid_model_and_token_limit_are_permanent_categories():
    class NotFoundError(Exception):
        status_code = 404

    class TokenLimitError(Exception):
        code = "context_length_exceeded"

    class Client:
        calls = 0

        def __init__(self, error):
            self.error = error

        def invoke(self, messages):
            self.calls += 1
            raise self.error("safe test detail")

    for error, category in (
        (NotFoundError, LLMErrorCategory.INVALID_MODEL),
        (TokenLimitError, LLMErrorCategory.TOKEN_LIMIT),
    ):
        client = Client(error)
        with pytest.raises(LLMExecutionError) as raised:
            provider_for(client, retries=2).generate([], agent_name="analysis")
        assert client.calls == 1
        assert raised.value.category == category


def test_malformed_structured_response_is_not_retried():
    class Runnable:
        def invoke(self, messages):
            return {"raw": None, "parsed": None, "parsing_error": ValueError("private content")}

    class Client:
        calls = 0

        def with_structured_output(self, schema, **kwargs):
            return self

        def invoke(self, messages):
            self.calls += 1
            return Runnable().invoke(messages)

    client = Client()
    with pytest.raises(LLMExecutionError) as raised:
        provider_for(client, retries=2).generate(
            [], agent_name="reviewer", response_schema=EchoSchema
        )
    assert client.calls == 1
    assert raised.value.category == LLMErrorCategory.MALFORMED_RESPONSE


def test_invalid_provider_selection_fails_safely():
    with pytest.raises(LLMExecutionError) as raised:
        create_llm_provider(SimpleNamespace(mock_mode=False, llm_provider="gemini"))
    assert raised.value.category == LLMErrorCategory.CONFIGURATION
    assert "gemini" not in str(raised.value)


def test_structured_logs_allow_safe_metadata_but_not_prompt_fields():
    record = logging.LogRecord(
        name="agenthelm.llm",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="LLM request completed",
        args=(),
        exc_info=None,
    )
    record.provider = "groq"
    record.model = "owner-selected-model"
    record.input_tokens = 10
    record.prompt = "private prompt text"
    formatted = StructuredFormatter().format(record)
    assert '"provider": "groq"' in formatted
    assert '"input_tokens": 10' in formatted
    assert "private prompt text" not in formatted


class ProviderRejection(Exception):
    def __init__(self, status_code, code):
        super().__init__("private provider text")
        self.status_code = status_code
        self.body = {"error": {"code": code, "message": "private provider text"}}


def rejected_metadata(error):
    class Client:
        def invoke(self, messages):
            raise error

    with pytest.raises(LLMExecutionError) as raised:
        provider_for(Client()).generate([], agent_name="analysis")
    return raised.value.metadata


def test_provider_failure_records_status_code_and_type(caplog):
    with caplog.at_level(logging.ERROR):
        metadata = rejected_metadata(ProviderRejection(400, "tool_use_failed"))
    assert metadata.provider_status == 400
    assert metadata.provider_code == "tool_use_failed"
    assert metadata.error_type == "ProviderRejection"
    logged = StructuredFormatter().format(caplog.records[-1])
    assert '"provider_status": 400' in logged
    assert '"provider_code": "tool_use_failed"' in logged
    assert "private provider text" not in logged + metadata.model_dump_json()


@pytest.mark.parametrize("code", ["gsk_A1b2C3d4", "Free text about a prompt", 12, None])
def test_provider_code_that_is_not_a_plain_identifier_is_dropped(code):
    assert rejected_metadata(ProviderRejection(400, code)).provider_code is None


def test_truncated_structured_response_is_identified():
    class Client:
        def with_structured_output(self, schema, **kwargs):
            return self

        def invoke(self, messages):
            raw = SimpleNamespace(response_metadata={"finish_reason": "length"})
            return {"raw": raw, "parsed": None, "parsing_error": ValueError("private")}

    with pytest.raises(LLMExecutionError) as raised:
        provider_for(Client()).generate([], agent_name="writing", response_schema=EchoSchema)
    assert raised.value.category == LLMErrorCategory.MALFORMED_RESPONSE
    assert raised.value.metadata.provider_code == "finish_length"


def test_blank_plain_text_reply_is_rejected():
    class Client:
        def invoke(self, messages):
            return SimpleNamespace(content="  \n")

    with pytest.raises(LLMExecutionError) as raised:
        provider_for(Client()).generate([], agent_name="supervisor")
    assert raised.value.category == LLMErrorCategory.MALFORMED_RESPONSE
