"""Every live run leaves a trace of its steps, without any prompt, answer or error text."""

import json

import pytest

from examples import show_trace
from llm.exceptions import LLMErrorCategory, LLMExecutionError
from orchestration.tracing import configure_tracing
from tests.stubs import REAL_DOI
from tests.test_budget import cancelling_runtime, metered
from tests.test_replay import REVISE, offline, record, scripted  # noqa: F401


@pytest.fixture(autouse=True)
def tracing():
    configure_tracing()
    configure_tracing()  # Must not write every span twice.


def spans(tmp_path, result):
    path = tmp_path / f"{result['task_id']}.trace.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def named(items, start):
    return [item for item in items if item["name"].startswith(start)]


def test_a_run_is_traced_as_run_step_and_request(record, tmp_path):  # noqa: F811
    items = spans(tmp_path, record(metered(1000)).run("Investigate"))
    [run] = named(items, "agenthelm.run")
    steps, chats = named(items, "invoke_agent"), named(items, "chat")
    assert run["parent_id"] is None
    assert {step["parent_id"] for step in steps} == {run["span_id"]}
    assert {chat["parent_id"] for chat in chats} <= {step["span_id"] for step in steps}
    assert len({item["trace_id"] for item in items}) == 1
    assert len(chats) == 7
    assert run["attributes"]["agenthelm.status"] == "completed"
    assert run["attributes"]["agenthelm.tokens"] == 7000
    assert all(item["end"] >= item["start"] for item in items)
    [search] = named(items, "search")
    assert search["attributes"]["agenthelm.papers"] == 1


def test_requests_use_the_standard_names(record, tmp_path):  # noqa: F811
    chat = named(spans(tmp_path, record(scripted()).run("Investigate")), "chat")[0]
    assert chat["attributes"]["gen_ai.operation.name"] == "chat"
    assert chat["attributes"]["gen_ai.request.model"] == "stub"
    assert chat["attributes"]["gen_ai.agent.name"] == "supervisor"


def test_review_decisions_are_traced(record, tmp_path):  # noqa: F811
    result = record(scripted(reviews=[REVISE, {**REVISE, "decision": "APPROVED"}])).run("Go")
    reviews = named(spans(tmp_path, result), "invoke_agent reviewer")
    decisions = [item["attributes"]["agenthelm.review_decision"] for item in reviews]
    assert decisions[:2] == ["REVISION_REQUIRED", "APPROVED"]


def test_no_text_reaches_the_trace(record, tmp_path):  # noqa: F811
    model = scripted()
    original = model.generate

    def generate(*args, **kwargs):
        if len(model.calls) == 5:
            error = LLMExecutionError(LLMErrorCategory.CONNECTION)
            error.args = ("secret provider text",)
            raise error
        return original(*args, **kwargs)

    model.generate = generate
    result = record(model).run("A private question")
    items = spans(tmp_path, result)
    text = json.dumps(items)
    for private in ("private question", "secret provider text", "Report on", REAL_DOI):
        assert private not in text
    failed = [item for item in named(items, "chat") if item["error"]]
    assert [item["error"] for item in failed] == ["connection"]
    assert named(items, "agenthelm.run")[0]["error"] == "connection"


def test_a_cancelled_run_still_has_a_finished_trace(record, tmp_path):  # noqa: F811
    runtime, _ = cancelling_runtime(record, 4)
    result = runtime.run("Investigate")
    [run] = named(spans(tmp_path, result), "agenthelm.run")
    assert (run["attributes"]["agenthelm.status"], run["error"]) == ("cancelled", "cancelled")


def test_resuming_adds_to_the_same_file(record, tmp_path):  # noqa: F811
    runtime = record(scripted(fail_on=[4]))
    failed = runtime.run("Investigate")
    runtime.resume(failed["task_id"])
    runs = named(spans(tmp_path, failed), "agenthelm.run")
    assert [run["attributes"]["agenthelm.resumed"] for run in runs] == [False, True]


def test_runs_that_are_not_saved_leave_no_trace(record, tmp_path):  # noqa: F811
    record(scripted(), run_store_dir="").run("Investigate")
    assert list(tmp_path.glob("**/*.trace.jsonl")) == []


def test_a_trace_that_cannot_be_written_does_not_stop_the_run(record, tmp_path):  # noqa: F811
    (tmp_path / "blocked.trace.jsonl").mkdir()
    assert record(scripted()).run("Investigate", "blocked")["status"] == "completed"


def test_command_shows_a_timeline(record, tmp_path, capsys):  # noqa: F811
    result = record(metered(1000)).run("Investigate")
    show_trace.main([result["task_id"], "--runs", str(tmp_path)])
    printed = capsys.readouterr().out
    assert "completed" in printed
    assert "7 model calls" in printed
    assert "7,000 tokens" in printed
    assert printed.index("supervisor") < printed.index("research") < printed.index("writing")


def test_command_explains_a_missing_or_damaged_trace(tmp_path):
    (tmp_path / "bad.trace.jsonl").write_text("{", encoding="utf-8")
    for task_id in ("missing", "../outside", "bad"):
        with pytest.raises(SystemExit) as stopped:
            show_trace.main([task_id, "--runs", str(tmp_path)])
        assert "trace" in str(stopped.value)


def test_demo_trace_needs_nothing(offline, monkeypatch, tmp_path, capsys):  # noqa: F811
    offline()
    monkeypatch.chdir(tmp_path)
    show_trace.main(["--demo"])
    printed = capsys.readouterr().out
    assert "scripted" in printed
    assert "REVISION_REQUIRED" in printed
    assert list(tmp_path.iterdir()) == []
