"""Sending the same request twice with one key starts one run, not two."""

import pytest
from fastapi.testclient import TestClient

from api.routes.tasks import get_runtime
from app.main import app
from orchestration.graph import DuplicateRun
from tests.stubs import ScriptedLLM, planned
from tests.test_replay import record, scripted  # noqa: F401
from tests.test_resume import FULL_RUN


def test_same_key_returns_the_first_run(record):  # noqa: F811
    llm = scripted()
    runtime = record(llm)
    first = runtime.run("Investigate", idempotency_key="click-1")
    assert runtime.run("  Investigate ", idempotency_key="click-1") == first
    assert llm.calls == FULL_RUN


def test_same_key_is_remembered_after_a_restart(record):  # noqa: F811
    first = record(scripted()).run("Investigate", idempotency_key="click-1")
    llm = scripted()
    again = record(llm).run("Investigate", idempotency_key="click-1")
    assert (again["task_id"], again["final_response"]) == (
        first["task_id"],
        first["final_response"],
    )
    assert llm.calls == []


def test_other_keys_and_no_key_start_new_runs(record):  # noqa: F811
    runtime = record(scripted())
    keys = ["a", "b", None, None]
    assert len({runtime.run("Investigate", idempotency_key=k)["task_id"] for k in keys}) == 4


def test_a_key_cannot_be_reused_for_another_request(record):  # noqa: F811
    runtime = record(scripted())
    runtime.run("Investigate", idempotency_key="click-1")
    with pytest.raises(DuplicateRun, match="different request"):
        runtime.run("Something else", idempotency_key="click-1")


def test_a_second_click_during_the_run_does_not_start_another(record):  # noqa: F811
    refused = []

    class Clicking(ScriptedLLM):
        def generate(self, messages, **kwargs):
            with pytest.raises(DuplicateRun, match="in progress") as raised:
                runtime.run("Investigate", idempotency_key="click-1")
            refused.append(raised.value.task_id)
            return super().generate(messages, **kwargs)

    runtime = record(Clicking([planned("w1", "writing")]))
    result = runtime.run("Investigate", idempotency_key="click-1")
    assert result["status"] == "completed"
    assert set(refused) == {result["task_id"]}


def test_a_failed_run_is_returned_and_can_be_resumed_not_repeated(record):  # noqa: F811
    llm = scripted(fail_on=[6])
    runtime = record(llm)
    failed = runtime.run("Investigate", idempotency_key="click-1")
    assert runtime.run("Investigate", idempotency_key="click-1") == failed
    assert len(llm.calls) == 6
    done = runtime.resume(failed["task_id"])
    assert runtime.run("Investigate", idempotency_key="click-1") == done


def test_an_interrupted_run_asks_to_be_resumed(record):  # noqa: F811
    with pytest.raises(KeyboardInterrupt):
        record(scripted(crash_on=[4])).run("Investigate", idempotency_key="click-1")
    with pytest.raises(DuplicateRun, match="interrupted"):
        record(scripted()).run("Investigate", idempotency_key="click-1")


@pytest.mark.parametrize("key", ["", "   ", "x" * 201])
def test_unusable_keys_are_refused(record, key):  # noqa: F811
    with pytest.raises(ValueError):
        record(scripted()).run("Investigate", idempotency_key=key)


def test_api_accepts_the_key_as_a_header(record):  # noqa: F811
    llm = scripted()
    runtime = record(llm)
    app.dependency_overrides[get_runtime] = lambda: runtime
    try:
        client = TestClient(app)
        headers = {"Idempotency-Key": "click-1"}
        first = client.post("/tasks", json={"task": "Investigate"}, headers=headers)
        second = client.post("/tasks", json={"task": "Investigate"}, headers=headers)
        assert first.status_code == 200 and second.json() == first.json()
        assert llm.calls == FULL_RUN
        clash = client.post("/tasks", json={"task": "Other"}, headers=headers)
        assert clash.status_code == 409
        assert clash.json()["detail"]["task_id"] == first.json()["task_id"]
        bad = client.post("/tasks", json={"task": "Other"}, headers={"Idempotency-Key": " "})
        assert bad.status_code == 422
    finally:
        app.dependency_overrides.clear()
