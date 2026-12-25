"""Claims must be checkable against abstracts, and final answers must cite real papers."""

import json

import pytest

from agents.prompting import evidence_view
from orchestration.grounding import unsupported_dois
from tests.stubs import ScriptedLLM, planned


def paper(doi, title, abstract):
    return {
        "doi": doi,
        "title": title,
        "authors": ["A Researcher", "B Researcher"],
        "published": "2026",
        "url": f"https://doi.org/{doi}",
        "abstract": abstract,
    }


FULL = paper(
    "10.1000/full",
    "Small models pass an examination",
    "OPENING " + "method " * 280 + "feasibility though not yet the reliability",
)
BARE = paper("10.1000/bare", "A prompt library", None)
UNUSED = paper("10.1000/unused", "Something else", "Text.")


class Library:
    name = "stub"

    def search(self, query, *, limit=5):
        return [FULL, BARE, UNUSED]


def run(run_live, *finals, plan=None, **overrides):
    llm = ScriptedLLM(
        plan
        or [
            planned("r1", "research", search_query="model reliability evaluation"),
            planned("a1", "analysis", ["r1"]),
            planned("w1", "writing", ["a1"]),  # As in the live run: no direct research link.
        ],
        report="# Report on the evidence",
    )
    llm.research = {"content": "An explanation.", "sources": [FULL["doi"], BARE["doi"]]}
    llm.finals = list(finals)
    return run_live(llm, research=Library(), **overrides), llm


def messages_for(llm, agent_name):
    return [m for name, m in zip(llm.calls, llm.messages, strict=True) if name == agent_name]


def test_shortened_abstract_keeps_its_beginning_and_its_conclusion():
    [view] = evidence_view([FULL], 600)
    assert view["abstract"].startswith("OPENING")
    assert view["abstract"].endswith("not yet the reliability")
    assert "[truncated]" in view["abstract"]
    assert len(view["abstract"]) <= 620


def test_abstracts_are_sent_whole_when_there_is_room(run_live):
    _, llm = run(run_live)
    for messages in llm.messages[1:]:
        assert FULL["abstract"] in messages[1][1]


def test_every_later_step_sees_the_papers_even_through_an_indirect_dependency(run_live):
    _, llm = run(run_live)
    writing = messages_for(llm, "writing")
    final = messages_for(llm, "supervisor")[1:]
    reviews = messages_for(llm, "reviewer")
    assert (len(writing), len(final), len(reviews)) == (1, 1, 3)
    for messages in [*writing, *final, *reviews]:
        payload = messages[1][1]
        assert payload.count(FULL["abstract"]) == 1
        assert BARE["doi"] in payload
        assert UNUSED["doi"] not in payload


def test_unrelated_research_is_not_shown_to_an_agent(run_live):
    _, llm = run(run_live, plan=[planned("r1", "research"), planned("w1", "writing")])
    assert FULL["doi"] not in messages_for(llm, "writing")[0][1][1]


def test_final_step_receives_the_finished_draft_not_the_drafts_it_was_built_from(run_live):
    _, llm = run(run_live)
    payload = json.loads(messages_for(llm, "supervisor")[1][1][1])
    assert [item["task_id"] for item in payload["approved_agent_outputs"]] == ["w1"]


def test_everyone_is_told_not_to_infer_findings_without_an_abstract(run_live):
    _, llm = run(run_live)
    for messages in llm.messages[1:]:
        assert "never infer its methods or results from the title" in messages[0][1]
    for messages in messages_for(llm, "reviewer"):
        assert "Check every claim about a paper against its abstract" in messages[0][1]


def test_system_messages_fit_the_space_reserved_for_them(run_live):
    from agents.prompting import _RESERVED_TOKENS

    _, llm = run(run_live)
    assert max(len(messages[0][1]) / 4 for messages in llm.messages[1:]) <= _RESERVED_TOKENS


def test_references_are_added_from_retrieved_records(run_live):
    result, _ = run(run_live, "Feasible (10.1000/full). A library exists (10.1000/bare).")
    assert result["status"] == "completed"
    body, references = result["final_response"].split("\n\n## References\n")
    assert body == "Feasible (10.1000/full). A library exists (10.1000/bare)."
    assert references.splitlines() == [
        "- A Researcher, B Researcher (2026). Small models pass an examination. "
        "https://doi.org/10.1000/full",
        "- A Researcher, B Researcher (2026). A prompt library. https://doi.org/10.1000/bare "
        "(title only; findings unknown)",
    ]


def test_only_cited_papers_are_listed(run_live):
    result, _ = run(run_live, "Feasible (10.1000/full).")
    assert "10.1000/bare" not in result["final_response"]


def test_answer_without_citations_is_retried_once_and_then_accepted(run_live):
    result, llm = run(run_live, "Trust me.", "Feasible (10.1000/full).")
    assert result["status"] == "completed"
    assert result["final_response"].startswith("Feasible")
    assert "did not cite" in messages_for(llm, "supervisor")[-1][-1][1]
    assert len([e for e in result["llm_executions"] if e.agent_name == "supervisor"]) == 3


def test_answer_that_never_cites_fails(run_live):
    result, llm = run(run_live, "Trust me.")
    assert result["status"] == "failed"
    assert result["error_category"] == "uncited_answer"
    assert result["final_response"] == ""
    assert len(messages_for(llm, "supervisor")) == 3  # Plan, answer, one retry.


def test_final_answer_is_not_retried_when_retries_are_off(run_live):
    result, llm = run(run_live, "Trust me.", max_retries=0)
    assert result["error_category"] == "uncited_answer"
    assert len(messages_for(llm, "supervisor")) == 2


def test_answer_without_any_research_needs_no_citation(run_live):
    result, _ = run(run_live, "Hello.", plan=[planned("w1", "writing"), planned("w2", "writing")])
    assert result["final_response"] == "Hello."


@pytest.mark.parametrize("hyphen", ["-", "\u2010", "\u2011"])
def test_typographic_hyphens_do_not_make_a_real_doi_look_invented(hyphen):
    sources = ["https://doi.org/10.1000/a-b"]
    assert unsupported_dois(f"See 10.1000/a{hyphen}b.", sources, "") == []


def test_agent_sources_may_be_given_as_plain_dois(run_live):
    llm = ScriptedLLM([planned("r1", "research"), planned("w1", "writing", ["r1"])])
    llm.research = {"content": "An explanation.", "sources": [FULL["doi"]]}
    llm.replies["AgentReply"] = None
    original = llm.generate

    def generate(messages, *, agent_name, **kwargs):
        if agent_name == "writing":
            llm.replies["AgentReply"] = {
                "content": "# Report on the evidence",
                "sources": ["10.1000/FULL", "10.9999/invented"],
            }
        return original(messages, agent_name=agent_name, **kwargs)

    llm.generate = generate
    result = run_live(llm, research=Library())
    assert result["agent_outputs"][1].sources == [FULL["url"]]


def test_naming_a_title_without_its_doi_is_not_a_citation(run_live):
    result, _ = run(run_live, "See Small models pass an examination for proof.")
    assert result["error_category"] == "uncited_answer"


def test_everyone_must_mark_judgement_and_not_rank_papers(run_live):
    _, llm = run(run_live)
    for messages in llm.messages[1:]:
        assert "Our assessment:" in messages[0][1]
        assert "Never rank papers" in messages[0][1]


def test_reviewer_is_told_which_unmarked_additions_to_reject(run_live):
    _, llm = run(run_live)
    for messages in messages_for(llm, "reviewer"):
        assert "technical detail, benefit, limitation or ranking" in messages[0][1]


def test_unsupported_doi_is_reported_without_the_punctuation_around_it():
    assert unsupported_dois("Fell (10.9999/fake). See *10.9999/b*", [], "") == [
        "10.9999/fake",
        "10.9999/b",
    ]
