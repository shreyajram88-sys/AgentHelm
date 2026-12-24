"""Rate-limited calls wait as long as the provider asks, within a hard cap."""

import logging

import httpx
import openai
import pytest

from app.config import Settings
from app.logging_config import StructuredFormatter
from llm.exceptions import LLMErrorCategory, LLMExecutionError
from llm.factory import create_llm_provider
from tests.test_llm import FakeMessage, provider_for


@pytest.fixture
def sleeps(monkeypatch):
    recorded = []
    monkeypatch.setattr("llm.providers.langchain_compatible.time.sleep", recorded.append)
    return recorded


def rate_limited(retry_after=None):
    headers = {} if retry_after is None else {"retry-after": retry_after}
    request = httpx.Request("POST", "https://provider.invalid")
    response = httpx.Response(429, headers=headers, request=request)
    return openai.RateLimitError("private text", response=response, body=None)


class Client:
    def __init__(self, *errors):
        self.errors = list(errors)
        self.calls = 0

    def invoke(self, messages):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return FakeMessage()


def limited_provider(client, *, retries=2, max_wait=90):
    provider = provider_for(client, retries=retries)
    provider.rate_limit_max_wait_seconds = max_wait
    return provider


def test_waits_as_long_as_the_provider_asks(sleeps):
    client = Client(rate_limited("37"))
    result = limited_provider(client).generate([], agent_name="writing")
    assert sleeps == [37]
    assert client.calls == 2
    assert result.metadata.rate_limit_wait_seconds == 37


def test_requested_waits_do_not_use_up_ordinary_retries(sleeps):
    client = Client(*[rate_limited("10")] * 4)
    result = limited_provider(client, retries=1).generate([], agent_name="writing")
    assert sleeps == [10] * 4
    assert result.metadata.status == "success"


def test_wait_longer_than_the_cap_fails_immediately(sleeps):
    client = Client(rate_limited("600"))
    with pytest.raises(LLMExecutionError) as raised:
        limited_provider(client).generate([], agent_name="writing")
    assert raised.value.category == LLMErrorCategory.RATE_LIMIT
    assert sleeps == []
    assert client.calls == 1


@pytest.mark.parametrize(("header", "expected"), [("40", [40, 40]), ("0", [1] * 90)])
def test_total_waiting_per_call_is_capped(sleeps, header, expected):
    client = Client(*[rate_limited(header)] * 500)
    with pytest.raises(LLMExecutionError):
        limited_provider(client).generate([], agent_name="writing")
    assert sleeps == expected


@pytest.mark.parametrize("header", [None, "soon", "-5", "nan", "inf"])
def test_missing_or_invalid_header_uses_ordinary_backoff(sleeps, header):
    client = Client(*[rate_limited(header)] * 10)
    with pytest.raises(LLMExecutionError):
        limited_provider(client, retries=2).generate([], agent_name="writing")
    assert client.calls == 3


def test_disabling_retries_also_disables_waiting(sleeps):
    client = Client(rate_limited("5"))
    with pytest.raises(LLMExecutionError):
        limited_provider(client, retries=0).generate([], agent_name="writing")
    assert sleeps == []
    assert client.calls == 1


def test_wait_is_logged_without_provider_text(sleeps, caplog):
    with caplog.at_level(logging.WARNING):
        limited_provider(Client(rate_limited("37"))).generate([], agent_name="writing")
    logged = StructuredFormatter().format(caplog.records[0])
    assert '"wait_seconds": 37' in logged
    assert "private text" not in logged


def test_configured_cap_reaches_the_groq_provider():
    settings = Settings(
        _env_file=None,
        mock_mode=False,
        groq_api_key="test-only",
        groq_model="test-model",
        llm_rate_limit_max_wait_seconds=30,
    )
    assert create_llm_provider(settings).rate_limit_max_wait_seconds == 30
