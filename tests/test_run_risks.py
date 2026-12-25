"""Ways a run could waste requests, lose finished work, or publish something unchecked."""

import pytest

import agents.supervisor
from agents.base_agent import AgentReply
from orchestration.graph import build_workflow
from orchestration.grounding import unsupported_numbers
from tests.stubs import REAL_DOI, ScriptedLLM, StubResearch, planned
from tests.test_groq_requests import groq, settings_for  # noqa: F401
from tools.registry import build_default_registry

ABSTRACT = "Errors fell by 64.8% and agreement rose from 0.65 to 0.87."
PLAN = [planned("r1", "research"), planned("w1", "writing", ["r1"])]


def run(run_live, report, *, final=None, plan=PLAN, **overrides):
    llm = ScriptedLLM(plan, report=report, final=final)
    return run_live(llm, research=StubResearch(ABSTRACT), **overrides), llm


# The reviewed draft is the answer when it can be, so nothing unreviewed is published.


def test_reviewed_draft_with_citations_is_published_without_a_rewrite(run_live):
    report = f"# Report\n\nErrors fell by 64.8% ({REAL_DOI})."
    result, llm = run(run_live, report, final="An unreviewed rewrite.")
    assert result["status"] == "completed"
    assert result["final_response"].startswith(report)
    assert "## References" in result["final_response"]
    assert llm.calls.count("supervisor") == 1  # Only the plan.


def test_draft_without_citations_still_gets_the_final_step(run_live):
    result, llm = run(run_live, "# Report on the evidence", final=f"Errors fell ({REAL_DOI}).")
    assert result["final_response"].startswith("Errors fell")
    assert llm.calls.count("supervisor") == 2


def test_several_finished_drafts_are_still_combined(run_live):
    plan = [*PLAN, planned("w2", "writing", ["r1"])]
    result, llm = run(run_live, f"# Report ({REAL_DOI})", final=f"Both ({REAL_DOI}).", plan=plan)
    assert result["final_response"].startswith("Both")
    assert llm.calls.count("supervisor") == 2


def test_writer_is_told_that_the_sources_list_does_not_replace_citations(run_live):
    _, llm = run(run_live, "# Report on the evidence")
    writing = llm.messages[llm.calls.index("writing")]
    assert "listing it in sources is not enough" in writing[0][1]


# Numbers can be checked by code, so they are not left to the model's judgement.


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Fell by 64.8 %, k 0.65\u21920.87 (10.1000/a.9.9)", []),
        ("Fell by **64.8\u202f%**", []),
        ("Fell by 70%", ["70"]),
        ("Rose by 0.22", ["0.22"]),
        ("GPT-3.5 is never 100% reliable", []),
        ("## 2.1 Overview\n**2.2** Methods", []),
        ("You asked for 12.5%", []),
    ],
)
def test_unsupported_numbers(text, expected):
    assert (
        unsupported_numbers(text, [{"title": "T", "abstract": ABSTRACT}], "Use 12.5%") == expected
    )


def test_invented_number_in_a_draft_is_sent_back_without_a_model_review(run_live):
    result, llm = run(run_live, f"# Report: errors fell by 70% ({REAL_DOI})", max_retries=1)
    assert result["status"] == "failed"
    assert "70" in result["reviewer_feedback"][-1].feedback
    assert llm.calls.count("writing") == 2
    assert llm.calls.count("reviewer") == 1  # Research only.


def test_invented_number_in_the_final_step_is_rejected(run_live):
    result, _ = run(run_live, "# Report on the evidence", final=f"Errors fell by 70% ({REAL_DOI}).")
    assert result["error_category"] == "unsupported_number"
    assert result["final_response"] == ""


# One run may not use up the daily allowance.


def test_run_stops_at_its_request_limit(run_live):
    llm = ScriptedLLM([planned(f"w{i}", "writing") for i in range(5)])
    result = run_live(llm, max_llm_requests_per_run=5)
    assert result["status"] == "stopped_budget"
    assert result["error_category"] == "request_limit"
    assert len(llm.calls) == 5  # The plan and two tasks with their reviews.


def test_request_limit_counts_retries(run_live):
    llm = ScriptedLLM([planned("w1", "writing")])
    original = llm.generate

    def generate(*args, **kwargs):
        reply = original(*args, **kwargs)
        reply.metadata.retry_count = 4
        return reply

    llm.generate = generate
    assert run_live(llm, max_llm_requests_per_run=5)["error_category"] == "request_limit"
    assert len(llm.calls) == 1


# A specialist whose reply breaks the JSON format retries as plain text, for no extra request.


def test_rejected_specialist_reply_is_retried_as_plain_text(groq, monkeypatch):  # noqa: F811
    monkeypatch.setattr(agents.supervisor, "create_research_provider", lambda _: StubResearch())
    normal = groq.completion

    def completion(request):
        groq.invalid_replies = int(len(groq.requests) == 1)  # Reject the one after the plan.
        return normal(request)

    groq.completion = completion
    settings = settings_for(groq)
    result = build_workflow(settings, build_default_registry(settings)).run("Investigate")
    assert result["status"] == "completed"
    rejected, retry = groq.requests[1:3]
    assert rejected["response_format"]["json_schema"]["name"] == "AgentReply"
    assert "response_format" not in retry
    assert "plain text" in retry["messages"][-1]["content"]


def test_plain_text_reply_keeps_its_citations():
    reply = AgentReply.from_plain_text("Errors fell (10.1000/a). See 10.1000/b.")
    assert reply.content.startswith("Errors fell")
    assert reply.sources == ["10.1000/a", "10.1000/b"]


def test_plain_text_retry_accepts_json_anyway():
    reply = AgentReply.from_plain_text('{"content": "Hi", "sources": ["10.1000/a"]}')
    assert (reply.content, reply.sources) == ("Hi", ["10.1000/a"])
