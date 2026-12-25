"""Planning and review survive a rejected format, and doubtful wording is pointed out."""

import json

import pytest

import agents.supervisor
from agents.reviewer_agent import ReviewDraft
from orchestration.graph import build_workflow
from orchestration.grounding import claims_to_check
from orchestration.state import ReviewerDecision
from orchestration.task_decomposer import PlanDraft
from tests.stubs import REAL_DOI, ScriptedLLM, StubResearch, planned
from tests.test_groq_requests import REPLIES, groq, settings_for  # noqa: F401
from tools.registry import build_default_registry

PLAN_TEXT = json.dumps(REPLIES["PlanDraft"])


@pytest.mark.parametrize("text", [PLAN_TEXT, f"Here is the plan:\n```json\n{PLAN_TEXT}\n```"])
def test_plan_is_read_from_plain_text(text):
    assert [task.task_id for task in PlanDraft.from_plain_text(text).subtasks] == ["r1", "a1", "w1"]


@pytest.mark.parametrize("text", ["No plan.", "{}", '{"subtasks": ['])
def test_unreadable_plan_is_an_error(text):
    with pytest.raises(ValueError):
        PlanDraft.from_plain_text(text)


@pytest.mark.parametrize(
    ("text", "decision"),
    [
        ("APPROVED\nAll claims match.", ReviewerDecision.APPROVED),
        ("**Revision required**: remove the ranking.", ReviewerDecision.REVISION_REQUIRED),
        ('{"decision": "FAILED", "feedback": "Bad."}', ReviewerDecision.FAILED),
    ],
)
def test_review_is_read_from_plain_text(text, decision):
    draft = ReviewDraft.from_plain_text(text)
    assert draft.decision == decision
    assert draft.feedback


@pytest.mark.parametrize("text", ["Not approved.", "It could be APPROVED later.", "Fine", ""])
def test_unclear_review_is_never_taken_as_approval(text):
    with pytest.raises(ValueError):
        ReviewDraft.from_plain_text(text)


@pytest.mark.parametrize(("rejected", "reply"), [(0, PLAN_TEXT), (2, "APPROVED\nFine.")])
def test_run_survives_a_rejected_plan_or_review(groq, monkeypatch, rejected, reply):  # noqa: F811
    monkeypatch.setattr(agents.supervisor, "create_research_provider", lambda _: StubResearch())
    normal = groq.completion

    def completion(request):
        groq.invalid_replies = int(len(groq.requests) == rejected)
        answer = normal(request)
        if len(groq.requests) == rejected + 2:
            answer["choices"][0]["message"]["content"] = reply
        return answer

    groq.completion = completion
    groq.invalid_replies = int(rejected == 0)
    settings = settings_for(groq)
    result = build_workflow(settings, build_default_registry(settings)).run("Investigate")
    assert result["status"] == "completed"
    retry = groq.requests[rejected + 1]
    assert "response_format" not in retry
    assert "did not match the required JSON format" in retry["messages"][-1]["content"]


PAPERS = [
    {
        "doi": REAL_DOI,
        "title": "Code hallucination detection",
        "abstract": "The generated code is correct in syntax but contains mistakes in meaning. "
        "We combine static and dynamic analysis to detect hallucinations.",
    }
]


def test_overclaims_and_added_details_are_pointed_out():
    text = (
        "# Summary\n"
        "The paper combines static and dynamic analysis to detect hallucinations. "
        "Combining them yields the most robust detection. "
        "Immutable ledgers satisfy regulatory requirements worldwide. "
        "Our assessment: this is the best starting point."
    )
    assert claims_to_check(text, PAPERS) == [
        "Combining them yields the most robust detection.",
        "Immutable ledgers satisfy regulatory requirements worldwide.",
    ]


def test_only_a_few_short_claims_are_pointed_out():
    claims = claims_to_check(
        "This is the best unverified invention ever made. " * 1
        + " ".join(
            f"Gadget number{i} revolutionises unrelated industries {'x' * 300}." for i in range(20)
        ),
        PAPERS,
    )
    assert len(claims) == 5
    assert max(map(len, claims)) <= 172


def test_reviewer_receives_the_doubtful_claims(run_live):
    report = "# Report on the evidence\nThis approach is the best of all."
    llm = ScriptedLLM([planned("r1", "research"), planned("w1", "writing", ["r1"])], report=report)
    run_live(llm)
    reviews = [m for name, m in zip(llm.calls, llm.messages, strict=True) if name == "reviewer"]
    assert "claims_to_check" not in json.loads(reviews[0][1][1])
    assert json.loads(reviews[1][1][1])["claims_to_check"] == ["This approach is the best of all."]
    assert "claims_to_check" in reviews[1][0][1]
