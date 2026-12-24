"""Rejected research must be able to improve instead of repeating the same search."""

from datetime import date

import pytest

from research.crossref import ResearchRetrievalError
from tests.stubs import PROMPT_LIMIT, ScriptedLLM, planned

APPROVED = {"decision": "APPROVED", "feedback": "ok"}


def rejected(query=""):
    return {
        "decision": "REVISION_REQUIRED",
        "feedback": "Needs other papers.",
        "suggested_search_query": query,
    }


def paper(doi, title, abstract=None):
    return {
        "doi": doi,
        "title": title,
        "authors": [],
        "published": "2024",
        "url": f"https://doi.org/{doi}",
        "abstract": abstract,
    }


class Library:
    name = "stub"

    def __init__(self, shelves):
        self.shelves = shelves
        self.queries = []

    def search(self, query, *, limit=5):
        self.queries.append(query)
        found = self.shelves.get(query, [])
        if isinstance(found, Exception):
            raise found
        return found


def run_research(run_live, library, *reviews):
    llm = ScriptedLLM([planned("r1", "research", search_query="first")])
    llm.reviews = list(reviews)
    result = run_live(llm, research=library)
    return result, llm


def found_dois(result):
    evidence = result["agent_outputs"][0].structured_data["retrieved_evidence"]
    return [record["doi"] for record in evidence]


def test_rejection_searches_again_with_the_suggested_query_and_keeps_earlier_papers(run_live):
    library = Library({"first": [paper("10.1000/a", "A")], "second": [paper("10.1000/b", "B")]})
    result, _ = run_research(run_live, library, rejected(" second "), APPROVED)
    assert result["status"] == "completed"
    assert library.queries == ["first", "second"]
    assert found_dois(result) == ["10.1000/a", "10.1000/b"]
    assert result["agent_outputs"][0].sources == [
        "https://doi.org/10.1000/a",
        "https://doi.org/10.1000/b",
    ]


def test_merged_papers_are_deduplicated_by_doi_and_title(run_live):
    library = Library(
        {
            "first": [paper("10.1000/a", "Reliable Models: A Study")],
            "second": [
                paper("10.1000/A", "Renamed"),
                paper("10.1000/preprint", "Reliable models - a study"),
                paper("10.1000/b", "B"),
            ],
        }
    )
    result, _ = run_research(run_live, library, rejected("second"), APPROVED)
    assert found_dois(result) == ["10.1000/a", "10.1000/b"]


def test_duplicate_with_an_abstract_replaces_one_without(run_live):
    library = Library(
        {"first": [paper("10.1000/a", "A")], "second": [paper("10.1000/a", "A", "Findings.")]}
    )
    result, _ = run_research(run_live, library, rejected("second"), APPROVED)
    evidence = result["agent_outputs"][0].structured_data["retrieved_evidence"]
    assert [record["abstract"] for record in evidence] == ["Findings."]


def test_different_non_latin_titles_are_not_treated_as_duplicates(run_live):
    library = Library(
        {"first": [paper("10.1000/a", "可靠性")], "second": [paper("10.1000/b", "评估")]}
    )
    result, _ = run_research(run_live, library, rejected("second"), APPROVED)
    assert found_dois(result) == ["10.1000/a", "10.1000/b"]


@pytest.mark.parametrize("suggestion", ["", "FIRST"])
def test_same_search_is_never_repeated(run_live, suggestion):
    library = Library({"first": [paper("10.1000/a", "A")]})
    result, _ = run_research(run_live, library, rejected(suggestion), APPROVED)
    assert result["status"] == "completed"
    assert library.queries == ["first"]
    assert found_dois(result) == ["10.1000/a"]


@pytest.mark.parametrize("outcome", [[], ResearchRetrievalError("down")])
def test_failed_follow_up_search_keeps_earlier_papers_and_says_so(run_live, outcome):
    library = Library({"first": [paper("10.1000/a", "A")], "second": outcome})
    result, _ = run_research(run_live, library, rejected("second"), APPROVED)
    output = result["agent_outputs"][0]
    assert result["status"] == "completed"
    assert found_dois(result) == ["10.1000/a"]
    assert output.structured_data["retrieval_status"] == "follow_up_search_failed"


def test_first_search_failure_still_fails_the_run(run_live):
    result, _ = run_research(run_live, Library({}), APPROVED)
    assert result["status"] == "failed"
    assert result["error_category"] == "research_retrieval"


def test_retries_stay_bounded_when_every_review_rejects(run_live):
    shelves = {name: [paper(f"10.1000/{name}", name)] for name in ("first", "q2", "q3", "q4")}
    library = Library(shelves)
    result, _ = run_research(run_live, library, rejected("q2"), rejected("q3"), rejected("q4"))
    assert result["status"] == "failed"
    assert library.queries == ["first", "q2", "q3"]


def test_reviewer_sees_tried_queries_and_is_asked_for_a_new_one(run_live):
    library = Library({"first": [paper("10.1000/a", "A")]})
    _, llm = run_research(run_live, library, APPROVED)
    [(system, payload)] = [
        (messages[0][1], messages[1][1])
        for name, messages in zip(llm.calls, llm.messages, strict=True)
        if name == "reviewer"
    ]
    assert "suggested_search_query" in system
    assert '"search_queries": ["first"]' in payload


def test_prompts_stay_within_the_limit_after_repeated_merges(run_live):
    title = "A long but realistic paper title about language model reliability evaluation "
    shelves = {
        query: [paper(f"10.1000/{query}{i}", f"{title}{query}{i}", "x " * 2500) for i in range(5)]
        for query in ("first", "q2", "q3")
    }
    plan = [planned(f"r{i}", "research", search_query="first") for i in range(3)]
    plan.append(planned("a1", "analysis", ["r0", "r1", "r2"]))
    llm = ScriptedLLM(plan)
    llm.reviews = [rejected("q2"), rejected("q3"), APPROVED] * 3
    result = run_live(llm, research=Library(shelves))
    assert result["status"] == "completed"
    assert max(sum(len(text) for _, text in m) / 4 for m in llm.messages) <= PROMPT_LIMIT


def test_planner_knows_the_date_the_search_limits_and_not_to_add_constraints(run_live):
    llm = ScriptedLLM([planned("w1", "writing")])
    run_live(llm)
    system = llm.messages[0][0][1]
    assert f"Today's date is {date.today().isoformat()}." in system
    assert "up to 5 records per search" in system
    assert "cannot filter by date" in system
    assert "Do not add requirements the user did not ask for, such as date ranges" in system
