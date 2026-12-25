"""The real Groq client and workflow against a local server that misbehaves. No key, no internet."""

import threading
import time

import pytest

import agents.supervisor
from llm.exceptions import LLMErrorCategory, LLMExecutionError
from llm.factory import create_llm_provider
from llm.run_control import RunControl, RunStopped, active_control
from orchestration.graph import build_workflow
from tests.stubs import StubResearch
from tests.test_groq_requests import Answer, groq, settings_for  # noqa: F401
from tools.registry import build_default_registry

FAST = {"llm_retry_base_seconds": 0, "llm_retry_max_seconds": 0.01, "groq_tokens_per_minute": 0}


@pytest.fixture
def workflow(groq, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(agents.supervisor, "create_research_provider", lambda _: StubResearch())

    def build(**overrides):
        settings = settings_for(groq, **{**FAST, "run_store_dir": str(tmp_path), **overrides})
        return build_workflow(settings, build_default_registry(settings))

    return build


def ask(groq, control=None, **overrides):  # noqa: F811
    provider = create_llm_provider(settings_for(groq, **{**FAST, **overrides}))
    token = active_control.set(control)
    try:
        return provider.generate([("user", "x" * 400)], agent_name="test", response_schema=Answer)
    finally:
        active_control.reset(token)


@pytest.mark.parametrize("fault", ["drop", 500, 503])
def test_a_passing_fault_is_retried_and_the_run_completes(groq, workflow, fault):  # noqa: F811
    groq.faults = [fault, None, fault]
    result = workflow().run("Investigate")
    assert result["status"] == "completed", result["error"]


@pytest.mark.parametrize(
    ("fault", "category"),
    [("drop", "connection"), (500, "provider"), (401, "authentication"), (404, "invalid_model")],
)
def test_a_lasting_fault_fails_with_its_reason_and_can_resume(groq, workflow, fault, category):  # noqa: F811
    groq.faults = [None, None, *[fault] * 3]
    runtime = workflow()
    failed = runtime.run("Investigate")
    assert (failed["status"], failed["error_category"]) == ("failed", category)
    assert "test-only" not in str(failed)
    groq.faults = []
    assert runtime.resume(failed["task_id"])["status"] == "completed"


def test_a_garbage_reply_is_reported_without_repeating_its_text(groq):  # noqa: F811
    groq.faults = ["garbage"] * 3
    with pytest.raises(LLMExecutionError) as failed:
        ask(groq)
    assert failed.value.category == LLMErrorCategory.MALFORMED_RESPONSE
    assert "html" not in str(failed.value)


def test_a_slow_reply_times_out_and_is_retried(groq):  # noqa: F811
    groq.faults = ["slow"]
    assert ask(groq, llm_timeout_seconds=0.3).content.text == "Done."
    assert len(groq.requests) == 2


def test_cancelling_does_not_wait_for_a_slow_reply(groq, workflow):  # noqa: F811
    groq.faults = [None, "slow"]
    runtime = workflow()

    def cancel():
        groq.arrived.wait(5)
        runtime.cancel(runtime.running()[0])

    threading.Thread(target=cancel).start()
    started = time.monotonic()
    result = runtime.run("Investigate")
    assert time.monotonic() - started < 5
    assert result["status"] == "cancelled"
    sent = len(groq.requests)
    groq.release.set()
    time.sleep(0.2)  # The abandoned request ends without sending more or changing the run.
    assert len(groq.requests) == sent
    assert runtime.get_task(result["task_id"]) == result
    assert runtime.resume(result["task_id"])["status"] == "completed"


def test_running_out_of_time_does_not_wait_for_a_slow_reply(groq, workflow):  # noqa: F811
    groq.faults = [None, "slow"]
    started = time.monotonic()
    result = workflow(max_run_seconds=1.5).run("Investigate")
    assert time.monotonic() - started < 5
    assert (result["status"], result["error_category"]) == ("stopped_budget", "time_limit")


# Tokens are set aside before sending: 100 for the prompt here, plus the longest reply.


def test_a_request_that_might_not_fit_is_never_sent(groq):  # noqa: F811
    with pytest.raises(RunStopped) as stopped:
        ask(groq, RunControl(max_tokens=1099), llm_max_tokens=1000)
    assert stopped.value.category == "token_limit"
    assert groq.requests == []


def test_a_request_that_just_fits_is_sent(groq):  # noqa: F811
    control = RunControl(max_tokens=1100)
    ask(groq, control, llm_max_tokens=1000)
    assert len(groq.requests) == 1


def test_unusable_replies_count_towards_the_limit(groq):  # noqa: F811
    groq.invalid_replies = 1
    control = RunControl()
    ask(groq, control)
    assert control.tokens == 100 + 1000


def test_a_cut_off_reply_counts_as_the_longest_possible(groq):  # noqa: F811
    groq.finish_reason = "length"
    control = RunControl()
    with pytest.raises(LLMExecutionError):
        ask(groq, control, llm_max_tokens=2000, llm_max_retries=0)
    assert control.tokens == 100 + 2000


def test_refused_requests_do_not_count_as_tokens(groq):  # noqa: F811
    groq.faults = [500]
    control = RunControl()
    ask(groq, control)
    assert control.tokens == 0
