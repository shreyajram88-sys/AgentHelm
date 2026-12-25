"""Recordings can be rechecked against changed code, or forked to see what a change causes."""

import pytest

from examples import fork_run, replay_run
from orchestration.replay import ReplayError, fork, list_steps, recheck
from tests.stubs import REAL_DOI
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


def test_a_fake_citation_is_caught_before_publication(recorded, tmp_path):
    result = fork(tmp_path, recorded["task_id"], WRITING, REAL_DOI, FAKE)
    assert result.before.result == recorded
    after = result.after.result
    assert after["final_response"] == ""
    assert after["status"] != "completed"
    assert FAKE in after["reviewer_feedback"][-1].feedback
    assert "writing" in result.after.stopped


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
    assert "BEFORE: completed" in printed
    assert "AFTER: not published" in printed
    assert FAKE in printed
    assert "0 API requests" in printed


def test_fork_command_needs_a_complete_change(recorded, tmp_path):
    with pytest.raises(SystemExit):
        fork_run.main([recorded["task_id"], "--runs", str(tmp_path), "--step", "7"])


def test_recheck_command_names_changed_steps(recorded, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("agents.writing_agent.WritingAgent.system_instructions", "Rhyme.")
    replay_run.main([recorded["task_id"], "--runs", str(tmp_path), "--recheck"])
    printed = capsys.readouterr().out
    assert "7 (writing)" in printed
    assert "not what the model would say now" in printed
