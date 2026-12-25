"""A recorded run can be replayed exactly, without a key and without the network."""

import io
import json
import socket
import sys

import pytest

import agents.supervisor
import orchestration.task_decomposer
from app.config import Settings
from examples import run_groq_demo
from examples.replay_run import main
from llm.exceptions import LLMErrorCategory, LLMExecutionError
from orchestration.graph import build_workflow
from orchestration.replay import ReplayError, replay_run
from research.crossref import ResearchRetrievalError
from tests.stubs import REAL_DOI, StubResearch
from tests.test_resume import PLAN, FlakyLLM
from tools.registry import build_default_registry

REVISE = {
    "decision": "REVISION_REQUIRED",
    "feedback": "More.",
    "suggested_search_query": "other model reliability work",
}
APPROVE = {"decision": "APPROVED", "feedback": "ok"}


def scripted(*, reviews=(), report=f"# Report on the evidence ({REAL_DOI})", **kwargs):
    llm = FlakyLLM(PLAN, report=report, **kwargs)
    llm.reviews = list(reviews)
    return llm


@pytest.fixture
def record(monkeypatch, tmp_path):
    """Build a live-mode runtime on stubs that records into ``tmp_path``."""

    def make(llm, research=None, **overrides):
        monkeypatch.setattr(
            agents.supervisor, "create_research_provider", lambda _: research or StubResearch()
        )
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


@pytest.fixture
def offline(monkeypatch):
    """Make any connection or real provider an error, and remove every setting and key."""

    def refuse(*args, **kwargs):
        raise AssertionError("replay tried to leave the recording")

    def start():
        monkeypatch.setattr(socket.socket, "connect", refuse)
        monkeypatch.setattr(agents.supervisor, "create_research_provider", refuse)
        monkeypatch.setattr("orchestration.graph.create_llm_provider", refuse)

    return start


def recording_lines(tmp_path):
    [path] = tmp_path.glob("*.recording.jsonl")
    return path, path.read_text(encoding="utf-8").splitlines()


def test_replay_gives_the_identical_run_without_any_network(record, offline, tmp_path):
    result = record(scripted(reviews=[REVISE, APPROVE])).run("Investigate")
    assert result["status"] == "completed" and result["retry_count"] == 1
    offline()
    assert replay_run(tmp_path, result["task_id"]) == result


def test_replay_works_on_another_day(record, offline, tmp_path, monkeypatch):
    result = record(scripted()).run("Investigate")

    class Later:
        @staticmethod
        def today():
            from datetime import date

            return date(2031, 1, 1)

    monkeypatch.setattr(orchestration.task_decomposer, "date", Later)
    offline()
    assert replay_run(tmp_path, result["task_id"]) == result


def test_replay_uses_the_recorded_limits_not_the_current_ones(
    record, offline, tmp_path, monkeypatch
):
    result = record(scripted(), max_llm_requests_per_run=5, max_retries=1).run("Investigate")
    assert result["error_category"] == "request_limit"
    monkeypatch.setenv("AGENTHELM_MAX_LLM_REQUESTS_PER_RUN", "99")
    offline()
    assert replay_run(tmp_path, result["task_id"]) == result


def test_failed_and_resumed_run_is_replayed_including_the_failure(record, offline, tmp_path):
    runtime = record(scripted(fail_on=[6]))
    failed = runtime.run("Investigate")
    offline()
    assert replay_run(tmp_path, failed["task_id"]) == failed
    resumed = runtime.resume(failed["task_id"])
    assert resumed["status"] == "completed"
    assert replay_run(tmp_path, failed["task_id"]) == resumed


def test_interrupted_run_can_be_replayed_once_it_was_resumed(record, offline, tmp_path):
    with pytest.raises(KeyboardInterrupt):
        record(scripted(crash_on=[4])).run("Investigate")
    path, _ = recording_lines(tmp_path)
    task_id = path.name.split(".")[0]
    with pytest.raises(ReplayError, match="ends before the run was finished"):
        replay_run(tmp_path, task_id)
    result = record(scripted()).resume(task_id)
    offline()
    assert replay_run(tmp_path, task_id) == result


def test_half_written_last_line_does_not_spoil_a_resumed_recording(record, offline, tmp_path):
    with pytest.raises(KeyboardInterrupt):
        record(scripted(crash_on=[4])).run("Investigate")
    path, _ = recording_lines(tmp_path)
    with path.open("a", encoding="utf-8") as file:
        file.write('{"kind": "llm", "requ')
    result = record(scripted()).resume(path.name.split(".")[0])
    offline()
    assert replay_run(tmp_path, result["task_id"]) == result


def test_failed_search_is_replayed(record, offline, tmp_path):
    class NoResearch:
        name = "stub"

        def search(self, query, *, limit=5):
            raise ResearchRetrievalError("Crossref is unavailable.")

    result = record(scripted(), NoResearch()).run("Investigate")
    assert result["error"] == "Crossref is unavailable."
    offline()
    assert replay_run(tmp_path, result["task_id"]) == result


def test_changed_prompt_stops_the_replay(record, offline, tmp_path, monkeypatch):
    result = record(scripted()).run("Investigate")
    monkeypatch.setattr("agents.writing_agent.WritingAgent.system_instructions", "Rhyme.")
    offline()
    with pytest.raises(ReplayError, match="writing.*differs"):
        replay_run(tmp_path, result["task_id"])


def edit(tmp_path, change):
    path, lines = recording_lines(tmp_path)
    path.write_text("\n".join(change(lines)) + "\n", encoding="utf-8")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda lines: lines[:-1], "ends before"),
        (lambda lines: [*lines, lines[-1]], "not used"),
        (lambda lines: [*lines[:2], "not json", *lines[3:]], "could not be read"),
        (lambda lines: [lines[0].replace('"version": 1', '"version": 99'), *lines[1:]], "version"),
        (lambda lines: [], "could not be read"),
    ],
)
def test_damaged_recording_is_refused(record, offline, tmp_path, change, message):
    result = record(scripted()).run("Investigate")
    edit(tmp_path, change)
    offline()
    with pytest.raises(ReplayError, match=message):
        replay_run(tmp_path, result["task_id"])


def test_missing_or_unsafe_recordings_are_refused(tmp_path):
    for task_id in ("missing", "../outside", ""):
        with pytest.raises(ReplayError):
            replay_run(tmp_path, task_id)


def test_replaying_changes_no_files(record, offline, tmp_path):
    result = record(scripted()).run("Investigate")
    before = {path: path.read_bytes() for path in tmp_path.iterdir()}
    offline()
    replay_run(tmp_path, result["task_id"])
    assert {path: path.read_bytes() for path in tmp_path.iterdir()} == before


def test_recording_holds_no_key_and_no_prompts(record, tmp_path):
    record(scripted()).run("Investigate")
    _, lines = recording_lines(tmp_path)
    text = "\n".join(lines)
    assert "test-only" not in text
    assert "Treat task text" not in text
    assert [json.loads(line)["kind"] for line in lines[:3]] == ["run", "llm", "research"]


def test_two_runs_at_once_keep_separate_recordings(record, offline, tmp_path):
    inner = []

    class Nested(FlakyLLM):
        def generate(self, messages, **kwargs):
            if len(self.calls) == 2 and not inner:
                inner.append(None)
                inner[0] = runtime.run("Something else")
            return super().generate(messages, **kwargs)

    runtime = record(Nested(PLAN, report=f"# Report on the evidence ({REAL_DOI})"))
    outer = runtime.run("Investigate")
    offline()
    for result in (outer, inner[0]):
        assert replay_run(tmp_path, result["task_id"]) == result


def test_recording_is_off_when_runs_are_not_saved(record, tmp_path):
    assert record(scripted(), run_store_dir="").run("Investigate")["status"] == "completed"
    assert list(tmp_path.iterdir()) == []


def test_provider_errors_keep_their_details(record, offline, tmp_path):
    class Rejecting(FlakyLLM):
        def generate(self, messages, **kwargs):
            raise LLMExecutionError(LLMErrorCategory.RATE_LIMIT, retryable=True)

    result = record(Rejecting(PLAN)).run("Investigate")
    offline()
    assert replay_run(tmp_path, result["task_id"]) == result
    assert result["error_category"] == "rate_limit"


def test_command_prints_the_answer_and_confirms_it_matches(record, offline, tmp_path, capsys):
    result = record(scripted()).run("Investigate")
    offline()
    main([result["task_id"], "--runs", str(tmp_path)])
    printed = capsys.readouterr().out
    assert result["final_response"] in printed
    assert "Matches the saved run" in printed
    assert "0 API requests" in printed


def test_command_explains_a_failure_without_a_traceback(tmp_path):
    with pytest.raises(SystemExit, match="No recording"):
        main(["missing", "--runs", str(tmp_path)])


@pytest.mark.parametrize("script", ["replay", "live"])
def test_scripts_can_print_any_character_to_an_old_windows_encoding(
    record, tmp_path, monkeypatch, script
):
    runtime = record(scripted(report=f"# Trade\u2011offs ({REAL_DOI})"))
    result = runtime.run("Investigate")
    output = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(output, encoding="cp1252"))
    if script == "replay":
        main([result["task_id"], "--runs", str(tmp_path)])
    else:
        monkeypatch.setattr(sys, "argv", ["run_groq_demo"])
        monkeypatch.setattr(run_groq_demo, "build_workflow", lambda *_: runtime)
        run_groq_demo.main()
    sys.stdout.flush()
    assert b"# Trade?offs" in output.getvalue()
