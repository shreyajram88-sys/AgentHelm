"""Only the papers an approved research answer relies on reach the next agents."""

import pytest

from research.evidence import select_records
from tests.stubs import ScriptedLLM, planned

LONG_TITLE = "Trustworthy LLM Harnesses: A Measurement Framework"


def paper(doi, title):
    return {
        "doi": doi,
        "title": title,
        "authors": ["A Researcher"],
        "published": "2026",
        "url": f"https://doi.org/{doi}",
        "abstract": "Text.",
    }


PAPERS = [
    paper("10.1000/good.1", LONG_TITLE),
    paper("10.1000/good.10", "LLM Detectors"),
    paper("10.1000/boards", "Humidity robustness of circuit boards"),
]


class Library:
    name = "stub"

    def search(self, query, *, limit=5):
        return PAPERS


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Uses https://doi.org/10.1000/GOOD.1.", ["10.1000/good.1"]),
        ("Uses 10.1000/good.10", ["10.1000/good.10"]),
        ("Uses Trustworthy LLM\u2011Harnesses: a measurement framework", ["10.1000/good.1"]),
        ("LLM detectors are a broad topic.", []),
        ("", []),
    ],
)
def test_select_records(text, expected):
    assert [record["doi"] for record in select_records(PAPERS, text)] == expected


def run(run_live, research):
    plan = [
        planned("r1", "research", search_query="first"),
        planned("a1", "analysis", ["r1"]),
        planned("w1", "writing", ["r1", "a1"]),
    ]
    llm = ScriptedLLM(plan)
    llm.research = research
    result = run_live(llm, research=Library())
    prompts = [
        messages[1][1]
        for name, messages in zip(llm.calls, llm.messages, strict=True)
        if name not in {"research"} and messages is not llm.messages[0]
    ]
    return result, llm, prompts


def test_rejected_papers_do_not_reach_later_agents(run_live):
    result, _, prompts = run(
        run_live,
        {"content": "An explanation of the evidence.", "sources": ["10.1000/good.1"]},
    )
    assert result["status"] == "completed"
    assert any("10.1000/good.1" in prompt for prompt in prompts)
    assert not any("10.1000/boards" in prompt for prompt in prompts)
    assert result["agent_outputs"][0].sources == ["https://doi.org/10.1000/good.1"]


def test_every_retrieved_paper_stays_in_the_run_record(run_live):
    result, _, _ = run(run_live, {"content": "An explanation.", "sources": ["10.1000/good.1"]})
    assert len(result["agent_outputs"][0].structured_data["retrieved_evidence"]) == 3


def test_papers_named_in_the_answer_are_kept_even_if_not_listed_as_sources(run_live):
    result, _, _ = run(
        run_live,
        {"content": "See 10.1000/good.10 for detection.", "sources": ["10.1000/good.1"]},
    )
    assert result["agent_outputs"][0].sources == [
        "https://doi.org/10.1000/good.1",
        "https://doi.org/10.1000/good.10",
    ]


def test_all_papers_are_passed_on_when_the_answer_names_none(run_live):
    _, _, prompts = run(run_live, {"content": "An explanation.", "sources": ["10.9999/invented"]})
    assert any("10.1000/boards" in prompt for prompt in prompts)
    assert not any("10.9999/invented" in prompt for prompt in prompts)


def test_research_agent_is_asked_to_list_only_the_papers_it_uses(run_live):
    _, llm, _ = run(run_live, {"content": "An explanation.", "sources": []})
    [system] = [
        messages[0][1]
        for name, messages in zip(llm.calls, llm.messages, strict=True)
        if name == "research"
    ]
    assert "In sources, list the DOI of every record your explanation relies on" in system
