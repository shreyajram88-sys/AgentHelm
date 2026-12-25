"""With approval required, nothing is published until a person decides."""

import sys

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from api.routes.tasks import get_runtime
from app.main import app
from examples import decide_run, fork_run, run_groq_demo
from examples import replay_run as replay_command
from orchestration.graph import NotAwaitingApproval, RunNotResumable, build_workflow
from orchestration.replay import fork, recheck, replay_run
from orchestration.state import Decision
from tests.stubs import REAL_DOI
from tests.test_replay import offline, record, scripted  # noqa: F401
from tests.test_resume import FULL_RUN

APPROVE = Decision(action="approve")


@pytest.fixture
def waiting(record):  # noqa: F811
    model = scripted()
    runtime = record(model)
    return runtime, runtime.run("Investigate", require_approval=True), model


def test_the_answer_waits_and_is_not_published(waiting, tmp_path):
    runtime, state, _ = waiting
    assert state["status"] == "awaiting_approval"
    assert state["final_response"] == ""
    assert "Report on the evidence" in state["pending_answer"]
    assert "completed" not in [state["status"], runtime.get_task(state["task_id"])["status"]]


def test_approving_publishes_exactly_what_was_shown_without_more_requests(waiting):
    runtime, state, model = waiting
    result = runtime.decide(state["task_id"], APPROVE)
    assert (result["status"], result["final_response"]) == ("completed", state["pending_answer"])
    assert result["pending_answer"] == ""
    assert result["metadata"]["decision"]["action"] == "approve"
    assert model.calls == FULL_RUN


def test_approval_survives_a_restart(waiting, record):  # noqa: F811
    _, state, _ = waiting
    result = record(scripted()).decide(state["task_id"], APPROVE)
    assert result["final_response"] == state["pending_answer"]


def test_rejecting_never_returns_an_answer(waiting):
    runtime, state, _ = waiting
    result = runtime.decide(state["task_id"], Decision(action="reject", reason="Off topic."))
    assert (result["status"], result["final_response"]) == ("rejected", "")
    assert result["pending_answer"] == ""
    assert result["metadata"]["decision"]["reason"] == "Off topic."
    with pytest.raises(NotAwaitingApproval):
        runtime.decide(state["task_id"], APPROVE)
    with pytest.raises(RunNotResumable):
        runtime.resume(state["task_id"])


def test_an_edit_is_published_with_a_rebuilt_reference_list(waiting):
    runtime, state, _ = waiting
    text = f"Shorter ({REAL_DOI}).\n\n## References\n- Something I typed"
    result = runtime.decide(state["task_id"], Decision(action="edit", text=text))
    assert result["final_response"].startswith(f"Shorter ({REAL_DOI}).\n\n## References\n- A Res")
    assert "Something I typed" not in result["final_response"]


@pytest.mark.parametrize(
    "text", ["No citation.", f"Fell 99% ({REAL_DOI}).", f"See 10.9999/fake and {REAL_DOI}."]
)
def test_an_edit_must_pass_the_same_checks(waiting, text):
    runtime, state, _ = waiting
    with pytest.raises(ValueError):
        runtime.decide(state["task_id"], Decision(action="edit", text=text))
    assert runtime.get_task(state["task_id"])["status"] == "awaiting_approval"


@pytest.mark.parametrize(
    "fields",
    [
        {"action": "edit"},
        {"action": "reject"},
        {"action": "approve", "text": "Ignored?"},
        {"action": "publish"},
    ],
)
def test_incomplete_decisions_are_refused(fields):
    with pytest.raises(ValidationError):
        Decision(**fields)


def test_only_waiting_runs_can_be_decided(record):  # noqa: F811
    runtime = record(scripted())
    done = runtime.run("Investigate")
    with pytest.raises(NotAwaitingApproval):
        runtime.decide(done["task_id"], APPROVE)
    with pytest.raises(KeyError):
        runtime.decide("missing", APPROVE)


def test_a_waiting_run_is_neither_resumed_nor_repeated(record):  # noqa: F811
    model = scripted()
    runtime = record(model)
    options = {"idempotency_key": "click-1", "require_approval": True}
    state = runtime.run("Investigate", **options)
    assert runtime.run("Investigate", **options) == state
    with pytest.raises(RunNotResumable):
        runtime.resume(state["task_id"])
    assert model.calls == FULL_RUN


def test_approval_can_be_required_for_every_run(record):  # noqa: F811
    runtime = record(scripted(), require_approval=True)
    assert runtime.run("Investigate")["status"] == "awaiting_approval"
    # A caller may ask for approval, but may not switch off the server's rule.
    state = runtime.run("Investigate", require_approval=False)
    assert state["status"] == "awaiting_approval"


def test_failed_runs_do_not_ask_for_approval_until_they_finish(record):  # noqa: F811
    runtime = record(scripted(fail_on=[6]))
    failed = runtime.run("Investigate", require_approval=True)
    assert failed["status"] == "failed"
    assert runtime.resume(failed["task_id"])["status"] == "awaiting_approval"


def test_approval_works_in_mock_mode(settings, registry):
    runtime = build_workflow(settings, registry)
    state = runtime.run("Prepare a note", require_approval=True)
    assert runtime.decide(state["task_id"], APPROVE)["status"] == "completed"


def test_waiting_and_decided_runs_are_replayed_exactly(waiting, offline, tmp_path):  # noqa: F811
    runtime, state, _ = waiting
    offline()
    assert replay_run(tmp_path, state["task_id"]) == state
    result = runtime.decide(state["task_id"], APPROVE)
    assert replay_run(tmp_path, state["task_id"]) == result
    assert recheck(tmp_path, state["task_id"]).result == result


def test_an_old_approval_does_not_cover_a_changed_answer(waiting, offline, tmp_path):  # noqa: F811
    runtime, state, _ = waiting
    runtime.decide(state["task_id"], APPROVE)
    offline()
    changed = fork(tmp_path, state["task_id"], 7, "evidence", "findings").after
    assert changed.result["status"] == "awaiting_approval"
    assert "new approval" in changed.stopped


def test_api_approval(record):  # noqa: F811
    runtime = record(scripted())
    app.dependency_overrides[get_runtime] = lambda: runtime
    try:
        client = TestClient(app)
        first = client.post("/tasks", json={"task": "Investigate", "require_approval": True}).json()
        assert (first["status"], first["final_response"]) == ("awaiting_approval", "")
        assert first["pending_answer"]
        url = f"/tasks/{first['task_id']}/decision"
        assert client.get(f"/tasks/{first['task_id']}").json()["pending_answer"]
        assert client.post(url, json={"action": "edit", "text": "Uncited."}).status_code == 422
        assert client.post(url, json={"action": "reject"}).status_code == 422
        done = client.post(url, json={"action": "approve"})
        assert done.json()["final_response"] == first["pending_answer"]
        assert client.post(url, json={"action": "approve"}).status_code == 409
        missing = client.post("/tasks/missing/decision", json={"action": "approve"})
        assert missing.status_code == 404
    finally:
        app.dependency_overrides.clear()


# Deciding from the command line, without a server, key or network.


def decide(tmp_path, state, *arguments):
    decide_run.main([state["task_id"], "--runs", str(tmp_path), *arguments])


def test_command_shows_the_answer_before_anything_is_decided(waiting, tmp_path, capsys):
    runtime, state, _ = waiting
    decide(tmp_path, state)
    printed = capsys.readouterr().out
    assert state["pending_answer"] in printed
    assert "--approve" in printed
    assert runtime.store.load(state["task_id"])["status"] == "awaiting_approval"


def test_command_approves_offline(waiting, offline, tmp_path, capsys):  # noqa: F811
    runtime, state, _ = waiting
    offline()
    decide(tmp_path, state, "--approve")
    assert "completed" in capsys.readouterr().out
    assert runtime.store.load(state["task_id"])["final_response"] == state["pending_answer"]


def test_command_rejects_with_a_reason(waiting, tmp_path):
    runtime, state, _ = waiting
    decide(tmp_path, state, "--reject", "Off topic.")
    assert runtime.store.load(state["task_id"])["status"] == "rejected"


def test_command_explains_a_refused_edit(waiting, tmp_path):
    runtime, state, _ = waiting
    edited = tmp_path / "edited.md"
    edited.write_text("Uncited.", encoding="utf-8")
    with pytest.raises(SystemExit) as refused:
        decide(tmp_path, state, "--edit", str(edited))
    assert "did not cite" in str(refused.value)
    assert runtime.store.load(state["task_id"])["status"] == "awaiting_approval"


def test_command_refuses_runs_that_are_not_waiting(record, tmp_path):  # noqa: F811
    done = record(scripted()).run("Investigate")
    for task in (done, {"task_id": "missing"}):
        with pytest.raises(SystemExit):
            decide(tmp_path, task, "--approve")


def test_fork_and_replay_commands_describe_a_waiting_run(waiting, offline, tmp_path, capsys):  # noqa: F811
    _, state, _ = waiting
    offline()
    replay_command.main([state["task_id"], "--runs", str(tmp_path)])
    change = ["--step", "7", "--find", "evidence", "--replace", "findings"]
    fork_run.main([state["task_id"], "--runs", str(tmp_path), *change])
    printed = capsys.readouterr().out
    assert "AFTER: waiting for approval" in printed
    assert "None" not in printed


def test_a_decision_made_elsewhere_is_not_overruled(waiting, tmp_path):
    runtime, state, _ = waiting
    decide(tmp_path, state, "--reject", "Off topic.")
    assert runtime.get_task(state["task_id"])["status"] == "rejected"
    with pytest.raises(NotAwaitingApproval):
        runtime.decide(state["task_id"], APPROVE)


def test_live_demo_says_how_to_decide(waiting, monkeypatch, capsys):
    runtime, state, _ = waiting
    monkeypatch.setattr(sys, "argv", ["run_groq_demo"])
    monkeypatch.setattr(run_groq_demo, "build_workflow", lambda *_: runtime)
    runtime.run = lambda *_: state
    run_groq_demo.main()
    assert f"examples.decide_run {state['task_id']}" in capsys.readouterr().out
