"""Recordings can be rechecked against changed code, or forked to see what a change causes."""

import pytest

from examples import fork_run, tamper_demo
from examples import replay_run as replay_command
from orchestration.replay import LiveAnswers, ReplayError, fork, list_steps, recheck, replay_run
from tests.stubs import REAL_DOI, StubResearch
from tests.test_replay import APPROVE, REVISE, offline, record, scripted  # noqa: F401

FAKE = "10.9999/fake"
WRITING = 7  # Plan, search, research, review, analysis, review, writing, review.


@pytest.fixture
def recorded(record, offline):  # noqa: F811
    result = record(scripted()).run("Investigate")
    offline()
    return result


# Recheck: exact replay refuses changed prompts; recheck carries on and says what changed.


def test_recheck_of_unchanged_code_reports_no_changes(recorded, tmp_path):
    report = recheck(tmp_path, recorded["task_id"])
    assert report.result == recorded
    assert (report.changed, report.skipped, report.stopped) == ([], [], None)


def test_recheck_continues_past_a_changed_prompt_and_names_it(recorded, tmp_path, monkeypatch):
    monkeypatch.setattr("agents.writing_agent.WritingAgent.system_instructions", "Rhyme.")
    report = recheck(tmp_path, recorded["task_id"])
    assert report.result["final_response"] == recorded["final_response"]
    assert report.changed == [(WRITING, "writing")]


def test_recheck_applies_new_rules_to_old_replies(recorded, tmp_path, monkeypatch):
    monkeypatch.setattr("agents.reviewer_agent.unsupported_numbers", lambda *_: ["42%"])
    report = recheck(tmp_path, recorded["task_id"])
    assert "42%" in report.result["reviewer_feedback"][-1].feedback
    assert "writing" in report.stopped
    assert report.result["final_response"] == ""


def test_recheck_skips_replies_that_are_no_longer_needed(record, offline, tmp_path, monkeypatch):  # noqa: F811
    result = record(scripted(reviews=[REVISE, APPROVE])).run("Investigate")
    offline()
    approve = APPROVE

    from agents.reviewer_agent import ReviewerAgent
    from orchestration.state import ReviewFeedback

    original = ReviewerAgent.review

    def lenient(self, subtask, *args, **kwargs):
        if subtask.assigned_specialist.value == "research":
            return ReviewFeedback(**approve)
        return original(self, subtask, *args, **kwargs)

    monkeypatch.setattr(ReviewerAgent, "review", lenient)
    report = recheck(tmp_path, result["task_id"])
    assert report.result["status"] == "completed"
    assert [label for _, label in report.skipped] == ["reviewer", "search", "research", "reviewer"]


def test_recheck_replays_failures_and_resumes(record, offline, tmp_path):  # noqa: F811
    runtime = record(scripted(fail_on=[6]))
    result = runtime.resume(runtime.run("Investigate")["task_id"])
    offline()
    report = recheck(tmp_path, result["task_id"])
    assert report.result == result
    assert report.stopped is None


# Fork: change one recorded reply and compare.


def test_steps_can_be_listed(recorded, tmp_path):
    steps = list_steps(tmp_path, recorded["task_id"])
    assert [step.label for step in steps] == [
        "supervisor",
        "search",
        "research",
        "reviewer",
        "analysis",
        "reviewer",
        "writing",
        "reviewer",
    ]
    assert steps[WRITING - 1].number == WRITING
    assert "Report on the evidence" in steps[WRITING - 1].preview


def rejections(report):
    reviews = report.result["reviewer_feedback"]
    return [item.feedback for item in reviews if item.decision.value == "REVISION_REQUIRED"]


def test_a_fake_citation_is_caught_and_the_original_draft_stands_in(recorded, tmp_path):
    result = fork(tmp_path, recorded["task_id"], WRITING, REAL_DOI, FAKE)
    assert result.before.result == recorded
    [feedback] = rejections(result.after)
    assert FAKE in feedback
    assert result.after.stand_in == "writing"
    assert result.after.stopped is None
    assert result.after.result["final_response"] == recorded["final_response"]


def test_the_original_stands_in_only_once(record, offline, tmp_path):  # noqa: F811
    result = record(scripted(reviews=[APPROVE, APPROVE, APPROVE])).run("Investigate")
    offline()
    changed = fork(tmp_path, result["task_id"], WRITING + 1, "APPROVED", "REVISION_REQUIRED")
    assert changed.after.stand_in is None  # A review was changed, so no draft can stand in.
    assert "another writing reply" in changed.after.stopped
    assert changed.after.result["final_response"] == ""


def test_a_harmless_change_reaches_the_answer_and_marks_later_steps(recorded, tmp_path):
    result = fork(tmp_path, recorded["task_id"], WRITING, "evidence", "findings")
    assert result.after.result["status"] == "completed"
    assert "Report on the findings" in result.after.result["final_response"]
    assert result.after.changed == [(WRITING + 1, "reviewer")]


def test_a_search_result_can_be_changed(recorded, tmp_path):
    result = fork(tmp_path, recorded["task_id"], 2, "fewer errors", "more errors")
    [paper] = result.after.result["agent_outputs"][0].structured_data["retrieved_evidence"]
    assert "more errors" in paper["abstract"]


@pytest.mark.parametrize(
    ("step", "find", "message"),
    [(WRITING, "absent", "not found"), (99, "x", "no step 99"), (0, "x", "no step 0")],
)
def test_impossible_changes_are_refused(recorded, tmp_path, step, find, message):
    with pytest.raises(ReplayError, match=message):
        fork(tmp_path, recorded["task_id"], step, find, "y")


def test_forking_never_changes_the_recording(recorded, tmp_path):
    before = {path: path.read_bytes() for path in tmp_path.iterdir()}
    fork(tmp_path, recorded["task_id"], WRITING, REAL_DOI, FAKE)
    assert {path: path.read_bytes() for path in tmp_path.iterdir()} == before


def test_fake_citation_is_sent_back_in_an_ordinary_run_too(record):  # noqa: F811
    llm = scripted(report=f"# Report on the evidence ({FAKE})")
    result = record(llm, max_retries=1).run("Investigate")
    assert result["status"] == "failed"
    assert FAKE in result["reviewer_feedback"][-1].feedback


# Commands


def test_fork_command_lists_steps_then_shows_both_results(recorded, tmp_path, capsys):
    folder = ["--runs", str(tmp_path)]
    fork_run.main([recorded["task_id"], *folder])
    assert "7. writing" in capsys.readouterr().out
    change = ["--step", "7", "--find", REAL_DOI, "--replace", FAKE]
    fork_run.main([recorded["task_id"], *folder, *change])
    printed = capsys.readouterr().out
    assert "BEFORE: published" in printed
    assert "AFTER: published after a correction" in printed
    assert f"Caught: These DOIs were not retrieved; remove them: {FAKE}." in printed
    assert "standing in" in printed
    assert "0 API requests" in printed


def test_fork_command_needs_a_complete_change(recorded, tmp_path):
    with pytest.raises(SystemExit):
        fork_run.main([recorded["task_id"], "--runs", str(tmp_path), "--step", "7"])


def test_recheck_command_names_changed_steps(recorded, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("agents.writing_agent.WritingAgent.system_instructions", "Rhyme.")
    replay_command.main([recorded["task_id"], "--runs", str(tmp_path), "--recheck"])
    printed = capsys.readouterr().out
    assert "7 (writing)" in printed
    assert "not what the model would say now" in printed


# Live answers: only the steps that changed are asked again, and only when requested.


def live_answers(max_requests=6, **kwargs):
    llm = scripted(report=f"# Corrected report on the evidence ({REAL_DOI})", **kwargs)
    return LiveAnswers(llm, StubResearch(), max_requests), llm


def test_live_fork_asks_only_for_steps_that_changed(recorded, tmp_path):
    live, llm = live_answers()
    result = fork(tmp_path, recorded["task_id"], WRITING, REAL_DOI, FAKE, live=live)
    # The fake is caught by code; the model writes a new draft and reviews it.
    assert llm.calls == ["writing", "reviewer"]
    assert live.used == 2
    assert FAKE in rejections(result.after)[0]
    assert result.after.result["final_response"].startswith("# Corrected report")
    assert result.after.stand_in is None
    assert result.before.result == recorded


def test_live_fork_reuses_a_review_when_the_correction_restores_the_original(recorded, tmp_path):
    llm = scripted()
    live = LiveAnswers(llm, StubResearch(), 6)
    fork(tmp_path, recorded["task_id"], WRITING, REAL_DOI, FAKE, live=live)
    assert llm.calls == ["writing"]


def test_live_fork_is_recorded_so_its_answers_are_never_paid_for_twice(recorded, tmp_path):
    before = {path: path.read_bytes() for path in tmp_path.iterdir()}
    live, _ = live_answers()
    result = fork(tmp_path, recorded["task_id"], WRITING, REAL_DOI, FAKE, live=live).after.result
    assert result["task_id"] != recorded["task_id"]
    assert replay_run(tmp_path, result["task_id"]) == result
    assert all(path.read_bytes() == data for path, data in before.items())


def test_live_fork_stops_at_its_request_cap(recorded, tmp_path):
    live, llm = live_answers(max_requests=1)
    result = fork(tmp_path, recorded["task_id"], WRITING, REAL_DOI, FAKE, live=live)
    assert llm.calls == ["writing"]
    assert "limit of 1 live requests" in result.after.stopped


def test_live_request_count_includes_retries(recorded, tmp_path):
    live, llm = live_answers(max_requests=3)
    original = llm.generate

    def generate(*args, **kwargs):
        reply = original(*args, **kwargs)
        reply.metadata.retry_count = 2
        return reply

    llm.generate = generate
    fork(tmp_path, recorded["task_id"], WRITING, REAL_DOI, FAKE, live=live)
    assert (len(llm.calls), live.used) == (1, 3)


def test_live_failure_is_counted_and_reported(recorded, tmp_path):
    live, _ = live_answers(fail_on=[1])
    result = fork(tmp_path, recorded["task_id"], WRITING, REAL_DOI, FAKE, live=live)
    assert result.after.result["status"] == "failed"
    assert live.used == 1


def test_fork_command_refuses_live_in_mock_mode(recorded, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("AGENTHELM_MOCK_MODE", "true")
    change = ["--step", "7", "--find", REAL_DOI, "--replace", FAKE, "--live"]
    with pytest.raises(SystemExit):
        fork_run.main([recorded["task_id"], "--runs", str(tmp_path), *change])
    assert "--live needs" in capsys.readouterr().err


def test_tamper_demo_catches_everything_offline(offline, monkeypatch, tmp_path, capsys):  # noqa: F811
    offline()
    monkeypatch.chdir(tmp_path)
    tamper_demo.main()
    printed = capsys.readouterr().out
    assert "scripted" in printed
    assert "10.9999/invented" in printed
    assert "remove or correct them: 95." in printed
    assert "0 finished steps repeated" in printed
    assert "3 of 3" in printed
    assert list(tmp_path.iterdir()) == []
