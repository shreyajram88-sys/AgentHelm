"""Prompts must stay small enough for a low tokens-per-minute provider limit."""

import pytest

from llm.exceptions import LLMErrorCategory, LLMExecutionError
from tests.stubs import PROMPT_LIMIT, ScriptedLLM, StubResearch, planned
from tests.test_llm import FakeMessage, provider_for

STANDARD_PLAN = [
    planned("r1", "research"),
    planned("r2", "research"),
    planned("r3", "research"),
    planned("a1", "analysis", ["r1", "r2", "r3"]),
    planned("w1", "writing", ["r1", "r2", "r3", "a1"]),
]


def prompts_for(llm, agent_name):
    return [
        messages[1][1]
        for name, messages in zip(llm.calls, llm.messages, strict=True)
        if name == agent_name
    ]


def estimated_tokens(messages):
    return sum(len(text) for _, text in messages) / 4


def test_every_prompt_fits_the_limit_with_the_longest_allowed_inputs(run_live):
    llm = ScriptedLLM(
        STANDARD_PLAN,
        analysis="A comparison. " + "analysis " * 900,
        report="# Report " + "finding " * 1000,
    )
    result = run_live(llm, research=StubResearch("evidence " * 555, count=5))
    assert result["status"] == "completed"
    assert max(estimated_tokens(messages) for messages in llm.messages) <= PROMPT_LIMIT


def test_agent_receives_only_its_declared_dependencies(run_live):
    llm = ScriptedLLM(
        [
            planned("r1", "research"),
            planned("r2", "research"),
            planned("a1", "analysis", ["r1"]),
        ]
    )
    run_live(llm)
    assert "Study of r2" not in prompts_for(llm, "research")[0]
    [analysis_prompt] = prompts_for(llm, "analysis")
    assert "Study of r1" in analysis_prompt
    assert "Study of r2" not in analysis_prompt


def test_evidence_is_sent_once_per_prompt(run_live):
    marker = "UNIQUEMARKER"
    llm = ScriptedLLM(
        [
            planned("r1", "research"),
            planned("a1", "analysis", ["r1"]),
            planned("w1", "writing", ["r1", "a1"]),
        ]
    )
    run_live(llm, research=StubResearch(marker))
    reviews = prompts_for(llm, "reviewer")
    assert prompts_for(llm, "analysis")[0].count(marker) == 1
    assert prompts_for(llm, "writing")[0].count(marker) == 1
    assert reviews[0].count(marker) == 1


def test_analysis_keeps_non_research_dependencies(run_live):
    llm = ScriptedLLM(
        [
            planned("r1", "research"),
            planned("w1", "writing"),
            planned("a1", "analysis", ["r1", "w1"]),
        ],
        report="# Report DRAFTMARKER",
    )
    run_live(llm)
    assert "DRAFTMARKER" in prompts_for(llm, "analysis")[0]


def test_full_abstract_is_kept_in_the_run_record(run_live):
    abstract = "evidence " * 555
    result = run_live(ScriptedLLM([planned("r1", "research")]), research=StubResearch(abstract))
    evidence = result["agent_outputs"][0].structured_data["retrieved_evidence"]
    assert evidence[0]["abstract"] == abstract


def test_planner_is_told_that_tasks_see_only_their_dependencies(run_live):
    llm = ScriptedLLM([planned("w1", "writing")])
    run_live(llm)
    assert "only sees the outputs of tasks listed in its dependencies" in llm.messages[0][0][1]


def test_oversized_prompt_is_refused_without_contacting_the_provider():
    class Client:
        calls = 0

        def invoke(self, messages):
            self.calls += 1
            return FakeMessage()

    client = Client()
    provider = provider_for(client)
    provider.max_prompt_tokens = 100
    with pytest.raises(LLMExecutionError) as raised:
        provider.generate([("human", "x" * 1000)], agent_name="writing")
    assert raised.value.category == LLMErrorCategory.TOKEN_LIMIT
    assert client.calls == 0
