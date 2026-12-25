"""Regression tests for the defects reproduced in the December 2026 audit."""

import json
from io import BytesIO
from unittest.mock import patch

import pytest

from app.config import Settings
from orchestration.graph import build_workflow
from research.crossref import CrossrefResearchProvider
from tests.stubs import REAL_DOI, ScriptedLLM, StubResearch, planned
from tools.registry import build_default_registry


def test_abstract_mentioning_incomplete_does_not_fail_review(run_live):
    llm = ScriptedLLM([planned("r1", "research")])
    result = run_live(llm, research=StubResearch("We impute incomplete data in cohorts."))
    assert result["status"] == "completed"
    assert result["retry_count"] == 0


@pytest.mark.parametrize(
    "term", ["trade-offs", "trade\u2011offs", "trade offs", "tradeoffs", "Comparative"]
)
def test_analysis_may_spell_tradeoff_any_common_way(run_live, term):
    llm = ScriptedLLM([planned("a1", "analysis")], analysis=f"The {term} of each option differ.")
    assert run_live(llm)["status"] == "completed"


@pytest.mark.parametrize(
    "draft",
    [
        "| Study | Result |\n|---|---|\n"
        f"| Cooper 2023, DOI: {REAL_DOI} | 223.71 vs 222.58, p > 0.05 |",
        f"The only usable study found no significant change (doi:{REAL_DOI}).",
    ],
)
def test_analysis_of_cited_papers_is_judged_by_the_reviewer_not_by_one_word(run_live, draft):
    """A live run failed on 2026-12-25 because a good table never said "compare"."""
    plan = [planned("r1", "research"), planned("a1", "analysis", ["r1"])]
    llm = ScriptedLLM(plan, analysis=draft)
    result = run_live(llm)
    assert result["status"] == "completed"
    assert llm.calls.count("analysis") == 1


def test_analysis_without_papers_or_comparison_is_sent_back(run_live):
    llm = ScriptedLLM([planned("a1", "analysis")], analysis="Both options were considered here.")
    result = run_live(llm)
    assert result["status"] == "failed"
    assert "comparison" in result["reviewer_feedback"][0].feedback


def test_planner_cannot_mark_its_own_tasks_completed(run_live):
    plan = [
        planned("r1", "research", status="completed", retry_count=2),
        planned("w1", "writing", ["r1"]),
    ]
    llm = ScriptedLLM(plan)
    result = run_live(llm)
    assert result["status"] == "completed"
    assert "research" in llm.calls
    assert all(task.retry_count == 0 for task in result["subtasks"])


def test_fabricated_doi_blocks_final_answer(run_live):
    llm = ScriptedLLM(
        [planned("r1", "research")], final="Proven by https://doi.org/10.9999/fabricated."
    )
    result = run_live(llm)
    assert result["status"] == "failed"
    assert result["error_category"] == "ungrounded_citation"
    assert result["final_response"] == ""


@pytest.mark.parametrize(
    "final",
    [
        f"Shown in [{REAL_DOI}](https://doi.org/{REAL_DOI}).",
        f"Shown previously (doi:{REAL_DOI.upper()}).",
    ],
)
def test_retrieved_doi_is_accepted_in_final_answer(run_live, final):
    result = run_live(ScriptedLLM([planned("r1", "research")], final=final))
    assert result["status"] == "completed"
    assert result["final_response"].startswith(final)


def test_doi_extending_a_retrieved_doi_is_still_blocked(run_live):
    llm = ScriptedLLM([planned("r1", "research")], final=f"See {REAL_DOI}.fake2 for proof.")
    assert run_live(llm)["error_category"] == "ungrounded_citation"


def test_doi_supplied_by_the_user_is_accepted(run_live):
    llm = ScriptedLLM([planned("r1", "research")], final="Regarding 10.5555/from-user: done.")
    result = run_live(llm, request="Investigate 10.5555/from-user")
    assert result["status"] == "completed"


def test_tool_results_exclude_calls_made_by_another_run(monkeypatch):
    settings = Settings(_env_file=None, mock_mode=True)
    registry = build_default_registry(settings)
    runtime = build_workflow(settings, registry)
    tool = registry._tools["research_mock"]
    original = tool.execute
    other_runs = []

    def execute_while_another_run_happens(data):
        if not other_runs:
            other_runs.append(None)
            other_runs[0] = runtime.run("Research something else")
        return original(data)

    monkeypatch.setattr(tool, "execute", execute_while_another_run_happens)
    result = runtime.run("Research reliability")
    assert len(other_runs[0]["tool_results"]) == 3
    assert len(result["tool_results"]) == 3


def test_oversized_plan_is_rejected_before_any_agent_runs(run_live):
    llm = ScriptedLLM([planned(f"w{i}", "writing") for i in range(4)])
    result = run_live(llm, max_plan_tasks=3)
    assert result["status"] == "failed"
    assert "3" in result["error"]
    assert llm.calls == ["supervisor"]


def test_planner_is_told_the_task_limit(run_live):
    llm = ScriptedLLM([planned("w1", "writing")])
    run_live(llm, max_plan_tasks=3)
    assert "at most 3 subtasks" in llm.messages[0][0][1]


def crossref_search(items):
    body = BytesIO(json.dumps({"message": {"items": items}}).encode())
    with patch("research.crossref.urlopen", return_value=body):
        return CrossrefResearchProvider().search("query")


def test_null_crossref_author_does_not_discard_other_records():
    records = crossref_search(
        [
            {"DOI": "10.1000/a", "title": ["Good"], "author": [{"family": "Lovelace"}]},
            {"DOI": "10.1000/b", "title": ["No authors"], "author": None},
        ]
    )
    assert [record["authors"] for record in records] == [["Lovelace"], []]


@pytest.mark.parametrize("date_parts", [[[None]], [None], [[]]])
def test_empty_crossref_date_is_reported_as_missing(date_parts):
    item = {"DOI": "10.1000/a", "title": ["Good"], "created": {"date-parts": date_parts}}
    assert crossref_search([item])[0]["published"] is None
