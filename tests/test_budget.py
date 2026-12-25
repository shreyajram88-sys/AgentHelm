"""A run never exceeds its limits, can be cancelled, and does not pay for repeated work."""

import threading
import time

import pytest
from fastapi.testclient import TestClient

from api.routes.tasks import get_runtime
from app.main import app
from llm.run_control import RunControl, RunStopped, active_control
from orchestration.replay import replay_run
from tests.stubs import StubResearch
from tests.test_rate_limit import Client, limited_provider, rate_limited
from tests.test_replay import APPROVE, REVISE, offline, record, scripted  # noqa: F401
from tests.test_resume import FULL_RUN


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def metered(tokens, **kwargs):
    """A scripted model that reports the same token use for every reply."""
    llm = scripted(**kwargs)
    original = llm.generate

    def generate(*args, **kwargs):
        reply = original(*args, **kwargs)
        reply.metadata.total_tokens = tokens
        return reply

    llm.generate = generate
    return llm


@pytest.mark.parametrize("limit", range(1, 7))
def test_no_run_makes_more_requests_than_its_limit(record, limit):  # noqa: F811
    llm = scripted()
    result = record(llm, max_llm_requests_per_run=limit).run("Investigate")
    assert (result["status"], result["error_category"]) == ("stopped_budget", "request_limit")
    assert result["final_response"] == ""
    assert len(llm.calls) == limit


def test_a_run_exactly_at_its_limit_completes(record):  # noqa: F811
    result = record(scripted(), max_llm_requests_per_run=7).run("Investigate")
    assert result["status"] == "completed"


def test_tokens_exceed_the_limit_by_at_most_one_reply(record):  # noqa: F811
    llm = metered(1000)
    result = record(llm, max_run_tokens=2500).run("Investigate")
    assert (result["status"], result["error_category"]) == ("stopped_budget", "token_limit")
    assert len(llm.calls) == 3


def test_time_limit_stops_before_the_next_request(record, monkeypatch):  # noqa: F811
    clock = Clock()
    monkeypatch.setattr("llm.run_control.monotonic", clock)
    model = scripted()
    original = model.generate

    def generate(*args, **kwargs):
        clock.now += 40
        return original(*args, **kwargs)

    model.generate = generate
    result = record(model, max_run_seconds=100).run("Investigate")
    assert (result["status"], result["error_category"]) == ("stopped_budget", "time_limit")
    assert len(model.calls) == 3


def test_a_stopped_run_can_be_resumed_with_a_fresh_allowance(record):  # noqa: F811
    model = metered(1000)
    runtime = record(model, max_run_tokens=3500)
    stopped = runtime.run("Investigate")
    result = runtime.resume(stopped["task_id"])
    assert result["status"] == "completed"
    # The analysis was written but not yet approved, so only that step is repeated.
    assert model.calls == [*FULL_RUN[:4], *FULL_RUN[3:]]


def test_limits_can_be_turned_off(record):  # noqa: F811
    off = {"max_llm_requests_per_run": 0, "max_run_tokens": 0, "max_run_seconds": 0}
    assert record(metered(10**9), **off).run("Investigate")["status"] == "completed"


def with_control(control, action):
    token = active_control.set(control)
    try:
        return action()
    finally:
        active_control.reset(token)


def test_retries_inside_one_call_also_count():
    client = Client(*[rate_limited("0")] * 50)
    control = RunControl(max_requests=3)
    provider = limited_provider(client)
    control.wait = lambda seconds: None
    with pytest.raises(RunStopped) as stopped:
        with_control(control, lambda: provider.generate([], agent_name="writing"))
    assert stopped.value.category == "request_limit"
    assert client.calls == 3


def test_a_wait_that_cannot_end_in_time_is_not_started():
    control = RunControl(max_seconds=30)
    provider = limited_provider(Client(rate_limited("37")))
    with pytest.raises(RunStopped) as stopped:
        with_control(control, lambda: provider.generate([], agent_name="writing"))
    assert stopped.value.category == "time_limit"


def test_cancelling_ends_a_wait_at_once():
    control = RunControl()
    threading.Timer(0.05, control.cancel).start()
    with pytest.raises(RunStopped) as stopped:
        control.wait(30)
    assert stopped.value.status == "cancelled"


def cancelling_runtime(record, number):  # noqa: F811
    """Cancel from another thread, as the API does, during the given model call."""
    model = scripted()
    original = model.generate
    seen = []

    def generate(*args, **kwargs):
        reply = original(*args, **kwargs)
        if len(model.calls) == number and not seen:
            seen.extend(runtime.running())
            thread = threading.Thread(target=runtime.cancel, args=(seen[0],))
            thread.start()
            thread.join()
        return reply

    model.generate = generate
    runtime = record(model)
    return runtime, model


def test_a_cancelled_run_stops_after_the_current_request_and_can_continue(record):  # noqa: F811
    runtime, model = cancelling_runtime(record, 4)
    result = runtime.run("Investigate")
    assert (result["status"], result["final_response"]) == ("cancelled", "")
    assert len(model.calls) == 4
    assert runtime.running() == []
    assert runtime.resume(result["task_id"])["status"] == "completed"


def test_only_running_runs_can_be_cancelled(record):  # noqa: F811
    runtime = record(scripted())
    result = runtime.run("Investigate")
    assert runtime.cancel(result["task_id"]) is False
    assert runtime.cancel("missing") is False


def test_stops_are_replayed_exactly(record, offline, tmp_path):  # noqa: F811
    runtime, _ = cancelling_runtime(record, 4)
    cancelled = runtime.run("Investigate")
    offline()
    assert replay_run(tmp_path, cancelled["task_id"]) == cancelled
    resumed = runtime.resume(cancelled["task_id"])
    assert replay_run(tmp_path, cancelled["task_id"]) == resumed


@pytest.mark.parametrize("limits", [{"max_run_tokens": 2500}, {"max_llm_requests_per_run": 3}])
def test_budget_stops_are_replayed_exactly(record, offline, tmp_path, limits):  # noqa: F811
    result = record(metered(1000), **limits).run("Investigate")
    offline()
    assert replay_run(tmp_path, result["task_id"]) == result


def test_api_reports_stops_and_cancels(record):  # noqa: F811
    runtime = record(scripted(), max_llm_requests_per_run=3)
    app.dependency_overrides[get_runtime] = lambda: runtime
    try:
        client = TestClient(app)
        reply = client.post("/tasks", json={"task": "Investigate"})
        assert (reply.status_code, reply.json()["status"]) == (200, "stopped_budget")
        assert reply.json()["error_category"] == "request_limit"
        task_id = reply.json()["task_id"]
        assert client.get("/tasks/running").json() == {"task_ids": []}
        assert client.post(f"/tasks/{task_id}/cancel").status_code == 409
        assert client.post("/tasks/missing/cancel").status_code == 404
    finally:
        app.dependency_overrides.clear()


# Repeating rejected work wastes requests.

REJECT = {"decision": "REVISION_REQUIRED", "feedback": "Fix it."}


def test_a_rejected_repeat_ends_the_run(record):  # noqa: F811
    model = scripted(reviews=[APPROVE, REJECT])
    result = record(model, max_retries=5).run("Investigate")
    assert (result["status"], result["error_category"]) == ("failed", "repeated_output")
    assert model.calls.count("analysis") == 2


def test_an_approved_repeat_continues(record):  # noqa: F811
    result = record(scripted(reviews=[APPROVE, REJECT, APPROVE])).run("Investigate")
    assert result["status"] == "completed"


def test_research_may_repeat_itself_when_a_new_search_was_suggested(record):  # noqa: F811
    again = {**REVISE, "suggested_search_query": "a third reliability search"}
    model = scripted(reviews=[REVISE, again, APPROVE])
    assert record(model).run("Investigate")["status"] == "completed"


def test_a_draft_nobody_reviewed_does_not_count_as_sent_back(record):  # noqa: F811
    drafts = iter(["first", "second", "second", "third"])
    model = scripted(reviews=[APPROVE, REJECT, REJECT, APPROVE, APPROVE])
    original = model.generate

    def generate(*args, **kwargs):
        reply = original(*args, **kwargs)
        if kwargs["agent_name"] == "analysis":
            reply.content.content += f" Draft {next(drafts)}."
        return reply

    model.generate = generate
    # Stops after the second draft is written but before it is reviewed.
    runtime = record(model, max_llm_requests_per_run=6, max_retries=5)
    stopped = runtime.run("Investigate")
    assert stopped["status"] == "stopped_budget"
    assert runtime.resume(stopped["task_id"])["status"] == "completed"


@pytest.mark.parametrize("number", range(1, 8))
def test_a_run_can_be_cancelled_and_replayed_at_any_step(record, offline, tmp_path, number):  # noqa: F811
    runtime, model = cancelling_runtime(record, number)
    result = runtime.run("Investigate")
    assert (result["status"], len(model.calls)) == ("cancelled", number)
    offline()
    assert replay_run(tmp_path, result["task_id"]) == result


def test_cancelling_just_before_publication_publishes_nothing(record, offline, tmp_path):  # noqa: F811
    model = scripted()
    runtime = record(model)
    keep = runtime._keep

    def cancel_after_last_approval(state):
        if state["status"] == "review_approved" and len(model.calls) == len(FULL_RUN):
            assert runtime.cancel(state["task_id"])
        return keep(state)

    runtime._keep = cancel_after_last_approval
    result = runtime.run("Investigate")
    assert (result["status"], result["final_response"]) == ("cancelled", "")
    offline()
    assert replay_run(tmp_path, result["task_id"]) == result
    runtime._keep = keep
    resumed = runtime.resume(result["task_id"])
    assert resumed["status"] == "completed"
    assert replay_run(tmp_path, result["task_id"]) == resumed


def test_a_cancel_that_comes_too_late_is_refused(record):  # noqa: F811
    runtime = record(scripted())
    keep = runtime._keep
    answers = []

    def cancel_while_publishing(state):
        if state["status"] == "completed":
            answers.append(runtime.cancel(state["task_id"]))
        return keep(state)

    runtime._keep = cancel_while_publishing
    assert runtime.run("Investigate")["status"] == "completed"
    assert answers and not any(answers)


def test_cancelling_does_not_wait_for_a_slow_search(record):  # noqa: F811
    searching, release = threading.Event(), threading.Event()

    class SlowResearch(StubResearch):
        def search(self, *args, **kwargs):
            searching.set()
            release.wait(10)
            return super().search(*args, **kwargs)

    runtime = record(scripted(), research=SlowResearch(), tool_timeout_seconds=20)

    def cancel():
        searching.wait(5)
        runtime.cancel(runtime.running()[0])

    threading.Thread(target=cancel).start()
    started = time.monotonic()
    try:
        assert runtime.run("Investigate")["status"] == "cancelled"
        assert time.monotonic() - started < 5
    finally:
        release.set()
