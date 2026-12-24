"""Replays the papers and queries of a live run whose research was wrongly rejected.

Titles, authors and DOIs are the retrieved ones. Abstracts are filler of the same length.
"""

import json
from pathlib import Path

import pytest

from agents.prompting import evidence_view
from research.evidence import focused_query
from tests.stubs import PROMPT_LIMIT, ScriptedLLM, planned

RUN = json.loads(
    (Path(__file__).parent / "fixtures" / "rejected_live_run.json").read_text(encoding="utf-8")
)
PAPERS = [
    {**paper, "abstract": ("finding " * 400)[: paper["abstract_chars"]] or None}
    for paper in RUN["papers"]
]
QUERIES = [RUN["planned_query"], *RUN["suggested_queries"]]


class ReplayedSearch:
    name = "replay"

    def __init__(self):
        self.queries = []
        self.batches = [PAPERS[:5], PAPERS[5:9], PAPERS[9:]]

    def search(self, query, *, limit=5):
        self.queries.append(query)
        return self.batches.pop(0)


@pytest.fixture
def replay(run_live):
    llm = ScriptedLLM(
        [
            planned("T1", "research", search_query=RUN["planned_query"]),
            planned("T2", "analysis", ["T1"]),
            planned("T3", "writing", ["T1", "T2"]),
        ]
    )
    llm.reviews = [
        {"decision": "REVISION_REQUIRED", "feedback": "More.", "suggested_search_query": query}
        for query in RUN["suggested_queries"]
    ] + [{"decision": "APPROVED", "feedback": "ok"}]
    search = ReplayedSearch()
    return run_live(llm, research=search), llm, search


def test_every_agent_sees_the_authors_and_date_of_every_paper(replay):
    result, llm, _ = replay
    assert result["status"] == "completed"
    prompts = dict(zip(llm.calls, llm.messages, strict=True))  # Last prompt of each agent.
    research_reviews = [
        messages
        for name, messages in zip(llm.calls, llm.messages, strict=True)
        if name == "reviewer"
    ]
    for messages in (
        prompts["research"],
        research_reviews[2],
        prompts["analysis"],
        prompts["writing"],
    ):
        for paper in PAPERS:
            assert json.dumps(paper["published"]) in messages[1][1]
            for author in paper["authors"][:3]:
                assert json.dumps(author, ensure_ascii=False) in messages[1][1]


def test_agents_and_reviewer_know_that_shortening_is_deliberate(replay):
    _, llm, _ = replay
    for name, messages in zip(llm.calls, llm.messages, strict=True):
        if name in {"research", "analysis", "writing", "reviewer"}:
            assert "shortened on purpose" in messages[0][1]
    # All twelve papers together are too long to send whole.
    assert "[truncated]" in llm.messages[-1][1][1]


def test_replayed_searches_are_short_and_on_one_topic(replay):
    assert replay[2].queries == [
        "large language model reliability",
        "LLM robustness evaluation",
        "LLM reliability evaluation framework",
    ]


def test_replayed_prompts_stay_within_the_limit(replay):
    assert max(sum(len(text) for _, text in m) / 4 for m in replay[1].messages) <= PROMPT_LIMIT


def test_long_author_lists_are_shortened():
    record = {**PAPERS[0], "authors": ["A", "B", "C", "D", "E"]}
    assert evidence_view([record], 600)[0]["authors"] == ["A", "B", "C", "and 2 more"]


def test_details_missing_from_crossref_are_labelled_not_silently_dropped():
    [view] = evidence_view([{**PAPERS[0], "authors": [], "abstract": None}], 600)
    assert view["authors"] == ["not listed in Crossref"]
    assert view["abstract"] == "not available; title only, findings unknown"


def test_abstract_left_out_for_space_is_marked():
    [view] = evidence_view([PAPERS[0]], 0)
    assert view["abstract"] == "[truncated]"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  LLM   reliability evaluation ", "LLM reliability evaluation"),
        ("LLM, reliability, evaluation, safety", "LLM reliability evaluation"),
        ("model reliability testing; prompt safety", "model reliability testing"),
        ("one two three four five six seven eight nine", "one two three four five six seven eight"),
        (" , ; ", ""),
        ("", ""),
    ],
)
def test_focused_query(raw, expected):
    assert focused_query(raw) == expected
