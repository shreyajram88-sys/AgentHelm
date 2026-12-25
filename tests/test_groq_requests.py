"""Runs the real Groq client against a local server to check what is actually sent."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from pydantic import BaseModel

import agents.supervisor
from app.config import Settings
from llm.exceptions import LLMErrorCategory, LLMExecutionError
from llm.factory import create_llm_provider
from orchestration.graph import build_workflow
from tests.stubs import REAL_DOI, StubResearch, planned
from tools.registry import build_default_registry

# Features listed in Groq's structured-output documentation, plus harmless annotations.
SUPPORTED_KEYWORDS = {
    "$defs",
    "$ref",
    "additionalProperties",
    "anyOf",
    "description",
    "enum",
    "items",
    "properties",
    "required",
    "title",
    "type",
}
REPLIES = {
    "PlanDraft": {
        "subtasks": [
            planned("r1", "research"),
            planned("a1", "analysis", ["r1"]),
            planned("w1", "writing", ["r1", "a1"]),
        ]
    },
    "ReviewDraft": {"decision": "APPROVED", "feedback": "ok", "missing_items": []},
    "Answer": {"text": "Done."},
}
FINAL = f'## Summary\n\n| Paper | Result |\n|---|---|\n| "Real" | Fewer errors ({REAL_DOI}) |'


class Answer(BaseModel):
    text: str


AGENT_REPLY = {"content": "# Report: a comparison of the evidence", "sources": []}


class FakeGroq:
    def __init__(self):
        self.requests = []
        self.rate_limits = 0
        self.finish_reason = "stop"
        self.invalid_replies = 0
        self.faults = []  # One per request: "slow", "drop", "garbage" or an error status.
        self.arrived = threading.Event()  # Set when a request turns slow.
        self.release = threading.Event()  # Lets slow requests finish.
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                size = int(self.headers["content-length"])
                fake.requests.append(json.loads(self.rfile.read(size)))
                fault = fake.faults.pop(0) if fake.faults else None
                if fault == "slow":
                    fake.arrived.set()
                    fake.release.wait(10)
                elif fault == "drop":
                    self.close_connection = True
                    return
                elif fault == "garbage":
                    return self.reply(200, "<html>Not what you asked for</html>")
                elif fault:
                    return self.reply(fault, {"error": {"code": "test_error"}})
                if fake.rate_limits:
                    fake.rate_limits -= 1
                    self.reply(429, {"error": {"code": "rate_limit_exceeded"}}, "7")
                elif fake.invalid_replies:
                    fake.invalid_replies -= 1
                    self.reply(400, {"error": {"code": "json_validate_failed"}})
                else:
                    self.reply(200, fake.completion(fake.requests[-1]))

            def reply(self, status, payload, retry_after=None):
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                if retry_after:
                    self.send_header("retry-after", retry_after)
                try:
                    self.end_headers()
                    self.wfile.write(body)
                except ConnectionError:
                    pass  # The client stopped waiting.

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)

    def completion(self, request):
        response_format = request.get("response_format", {}).get("json_schema", {})
        content = FINAL
        if response_format:
            content = json.dumps(REPLIES.get(response_format["name"], AGENT_REPLY))
        if self.finish_reason == "length":
            content = content[:10]
        message = {"role": "assistant", "content": content}
        choice = {"index": 0, "finish_reason": self.finish_reason, "message": message}
        return {
            "id": "test",
            "object": "chat.completion",
            "created": 1,
            "model": "test-model",
            "choices": [choice],
            "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10},
        }


@pytest.fixture
def groq():
    fake = FakeGroq()
    thread = threading.Thread(target=fake.server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    yield fake
    fake.release.set()
    fake.server.shutdown()
    fake.server.server_close()


def settings_for(groq, **overrides):
    values = {"groq_model": "test-model", **overrides}
    return Settings(
        _env_file=None,
        mock_mode=False,
        groq_api_key="test-only",
        groq_base_url=f"http://127.0.0.1:{groq.server.server_port}/v1",
        **values,
    )


def assert_strict(schema):
    assert set(schema) <= SUPPORTED_KEYWORDS
    if schema.get("type") == "object":
        assert schema["additionalProperties"] is False
        assert sorted(schema["required"]) == sorted(schema["properties"])
    children = [*schema.get("properties", {}).values(), *schema.get("$defs", {}).values()]
    children += schema.get("anyOf", [])
    if "items" in schema:
        children.append(schema["items"])
    for child in children:
        assert_strict(child)


def test_all_but_the_final_request_use_a_strict_supported_schema(groq, monkeypatch):
    monkeypatch.setattr(agents.supervisor, "create_research_provider", lambda _: StubResearch())
    settings = settings_for(groq)
    result = build_workflow(settings, build_default_registry(settings)).run("Investigate")
    assert result["status"] == "completed"
    assert len(groq.requests) == 8
    # A long formatted answer often broke the JSON format, so it is requested as plain text.
    assert "response_format" not in groq.requests[-1]
    assert result["final_response"].startswith(FINAL)
    for request in groq.requests[:-1]:
        response_format = request["response_format"]["json_schema"]
        assert response_format["strict"] is True
        assert_strict(response_format["schema"])
    assert all(call.total_tokens == 10 for call in result["llm_executions"])


def generate_answer(settings, response_schema=Answer):
    return create_llm_provider(settings).generate(
        [("human", "hi")],
        agent_name="supervisor",
        response_schema=response_schema,
    )


def test_real_client_waits_for_a_rate_limit(groq, monkeypatch):
    sleeps = []
    monkeypatch.setattr("llm.providers.langchain_compatible.time.sleep", sleeps.append)
    groq.rate_limits = 1
    # The replaced sleep does not advance the clock, so local pacing would wait again.
    result = generate_answer(settings_for(groq, groq_tokens_per_minute=0))
    assert result.content.text == "Done."
    assert 7 in sleeps
    assert result.metadata.rate_limit_wait_seconds == 7


def test_reply_cut_off_by_the_token_limit_is_identified(groq):
    groq.finish_reason = "length"
    with pytest.raises(LLMExecutionError) as raised:
        generate_answer(settings_for(groq))
    assert raised.value.category == LLMErrorCategory.MALFORMED_RESPONSE
    assert raised.value.metadata.provider_code == "finish_length"


def test_plain_text_reply_cut_off_by_the_token_limit_is_not_accepted(groq):
    groq.finish_reason = "length"
    with pytest.raises(LLMExecutionError) as raised:
        generate_answer(settings_for(groq), response_schema=None)
    assert raised.value.metadata.provider_code == "finish_length"
    assert len(groq.requests) == 2


def test_invalid_reply_is_retried_once_asking_for_a_shorter_one(groq):
    groq.invalid_replies = 1
    result = generate_answer(settings_for(groq))
    first, second = [request["messages"] for request in groq.requests]
    assert result.content.text == "Done."
    assert result.metadata.retry_count == 1
    assert second[: len(first)] == first
    assert "shorter" in second[-1]["content"]


def test_invalid_replies_are_not_retried_more_than_once(groq):
    groq.invalid_replies = 5
    with pytest.raises(LLMExecutionError) as raised:
        generate_answer(settings_for(groq))
    assert len(groq.requests) == 2
    assert raised.value.category == LLMErrorCategory.MALFORMED_RESPONSE
    assert raised.value.metadata.provider_code == "json_validate_failed"


def test_invalid_reply_is_not_retried_when_retries_are_off(groq):
    groq.invalid_replies = 1
    with pytest.raises(LLMExecutionError):
        generate_answer(settings_for(groq, llm_max_retries=0))
    assert len(groq.requests) == 1


def test_cut_off_reply_is_also_retried_once(groq):
    groq.finish_reason = "length"
    with pytest.raises(LLMExecutionError):
        generate_answer(settings_for(groq))
    assert len(groq.requests) == 2


@pytest.mark.parametrize(
    ("model", "expected"), [("openai/gpt-oss-120b", "low"), ("another-model", None)]
)
def test_reasoning_effort_is_sent_only_to_models_that_support_it(groq, model, expected):
    generate_answer(settings_for(groq, groq_model=model))
    assert groq.requests[0].get("reasoning_effort") == expected


def test_largest_prompt_and_reply_fit_the_free_tokens_per_minute_limit(groq):
    settings = settings_for(groq)
    generate_answer(settings)
    reply_limit = groq.requests[0]["max_completion_tokens"]
    assert reply_limit >= 4096
    assert reply_limit + settings.llm_max_prompt_tokens <= 8000
