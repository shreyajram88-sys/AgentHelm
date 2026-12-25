"""A failed or interrupted run continues from its last finished step instead of starting over."""

import json

import pytest
from fastapi.testclient import TestClient

import agents.supervisor
from api.routes.tasks import get_runtime
from app.config import Settings
from app.main import app
from llm.exceptions import LLMErrorCategory, LLMExecutionError
from orchestration.graph import RunNotResumable, build_workflow
from tests.stubs import REAL_DOI, ScriptedLLM, StubResearch, planned
from tools.registry import build_default_registry

PLAN = [
    planned("r1", "research"),
    planned("a1", "analysis", ["r1"]),
    planned("w1", "writing", ["r1", "a1"]),
]


class FlakyLLM(ScriptedLLM):
    """Fails or crashes on chosen calls, counted from one."""

    def __init__(self, *args, fail_on=(), crash_on=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fail_on, self.crash_on = fail_on, crash_on

    def generate(self, messages, **kwargs):
        number = len(self.calls) + 1
        if number in self.crash_on:
            raise KeyboardInterrupt  # Like closing the program: no node can catch it.
        if number in self.fail_on:
            self.calls.append(kwargs["agent_name"])
            self.messages.append(messages)
            raise LLMExecutionError(LLMErrorCategory.CONNECTION)
        return super().generate(messages, **kwargs)


@pytest.fixture
def build(monkeypatch, tmp_path):
    monkeypatch.setattr(agents.supervisor, "create_research_provider", lambda _: StubResearch())

    def make(llm, **overrides):
        values = {"run_store_dir": str(tmp_path), **overrides}
        settings = Settings(
            _env_file=None,
            mock_mode=False,
            llm_provider="openai",
            openai_api_key="test-only",
            **values,
        )
        return build_workflow(settings, build_default_registry(settings), llm_provider=llm)

    return make


def flaky(**kwargs):
    return FlakyLLM(PLAN, report=f"# Report on the evidence ({REAL_DOI})", **kwargs)


FULL_RUN = ["supervisor", "research", "reviewer", "analysis", "reviewer", "writing", "reviewer"]


def test_resuming_repeats_only_the_unfinished_step(build):
    llm = flaky(fail_on=[6])
    runtime = build(llm)
    failed = runtime.run("Investigate")
    assert failed["status"] == "failed"
    result = runtime.resume(failed["task_id"])
    assert result["status"] == "completed"
    assert result["task_id"] == failed["task_id"]
    assert result["error"] is None and result["error_category"] is None
    assert llm.calls == [*FULL_RUN[:6], "writing", "reviewer"]


def test_a_new_process_can_resume_an_interrupted_run(build, tmp_path):
    with pytest.raises(KeyboardInterrupt):
        build(flaky(crash_on=[4])).run("Investigate")
    [saved] = tmp_path.glob("*.json")
    llm = flaky()
    result = build(llm).resume(saved.stem)
    assert result["status"] == "completed"
    assert llm.calls == FULL_RUN[3:]


def test_resuming_after_a_failed_final_step_repeats_only_that_step(build):
    llm = FlakyLLM(PLAN, fail_on=[8])
    runtime = build(llm)
    failed = runtime.run("Investigate")
    assert failed["status"] == "failed"
    assert runtime.resume(failed["task_id"])["status"] == "completed"
    assert llm.calls == [*FULL_RUN, "supervisor", "supervisor"]


def test_a_run_that_failed_while_planning_plans_again(build):
    llm = flaky(fail_on=[1])
    runtime = build(llm)
    failed = runtime.run("Investigate")
    assert runtime.resume(failed["task_id"])["status"] == "completed"
    assert llm.calls == ["supervisor", *FULL_RUN]


def test_resuming_gets_a_new_request_allowance(build):
    llm = flaky()
    runtime = build(llm, max_llm_requests_per_run=5)
    failed = runtime.run("Investigate")
    assert failed["error_category"] == "request_limit"
    assert runtime.resume(failed["task_id"])["status"] == "completed"
    assert llm.calls == FULL_RUN


def test_completed_unknown_and_unsafe_runs_cannot_be_resumed(build, tmp_path):
    runtime = build(flaky())
    done = runtime.run("Investigate")
    (tmp_path.parent / "outside.json").write_text("{}", encoding="utf-8")
    with pytest.raises(RunNotResumable):
        runtime.resume(done["task_id"])
    for task_id in ("missing", "../outside", "..\\outside", ""):
        with pytest.raises(KeyError):
            runtime.resume(task_id)


def test_a_running_run_cannot_be_resumed_at_the_same_time(build):
    runtime = None

    class Nosy(ScriptedLLM):
        def generate(self, messages, **kwargs):
            with pytest.raises(RunNotResumable):
                runtime.resume("run-1")
            return super().generate(messages, **kwargs)

    runtime = build(Nosy([planned("w1", "writing")]))
    assert runtime.run("Investigate", "run-1")["status"] == "completed"


def test_damaged_file_is_reported_as_missing(build, tmp_path):
    (tmp_path / "broken.json").write_text('{"task_id": ', encoding="utf-8")
    with pytest.raises(KeyError):
        build(flaky()).resume("broken")


def test_a_run_survives_being_unable_to_save(build, tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("", encoding="utf-8")
    assert build(flaky(), run_store_dir=str(blocked)).run("Investigate")["status"] == "completed"


def test_saving_can_be_turned_off(build, tmp_path):
    build(flaky(), run_store_dir="").run("Investigate")
    assert list(tmp_path.iterdir()) == []


def test_mock_runs_are_not_saved(registry, tmp_path):
    settings = Settings(_env_file=None, mock_mode=True, run_store_dir=str(tmp_path))
    build_workflow(settings, registry).run("Prepare a note")
    assert list(tmp_path.iterdir()) == []


def test_saved_runs_never_contain_the_key(build, tmp_path):
    build(flaky()).run("Investigate")
    [saved] = tmp_path.glob("*.json")
    assert json.loads(saved.read_text(encoding="utf-8"))["status"] == "completed"
    assert "test-only" not in saved.read_text(encoding="utf-8")


def test_api_resumes_and_reports_bad_requests(build):
    runtime = build(flaky(fail_on=[6]))
    app.dependency_overrides[get_runtime] = lambda: runtime
    try:
        client = TestClient(app)
        failed = client.post("/tasks", json={"task": "Investigate"})
        task_id = failed.json()["detail"]["task_id"]
        resumed = client.post(f"/tasks/{task_id}/resume")
        assert (resumed.status_code, resumed.json()["status"]) == (200, "completed")
        assert client.post(f"/tasks/{task_id}/resume").status_code == 409
        assert client.post("/tasks/missing/resume").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_saved_run_can_be_read_after_a_restart(build):
    done = build(flaky()).run("Investigate")
    assert build(flaky()).get_task(done["task_id"])["final_response"] == done["final_response"]
