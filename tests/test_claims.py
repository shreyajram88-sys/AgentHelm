"""Rules that compare a text with its abstracts; evals/wordings.py holds many more sentences."""

import pytest

from orchestration.claims import exaggerations, reversed_findings, unsupported_numbers
from orchestration.state import Decision
from tests.stubs import REAL_DOI, StubResearch
from tests.test_replay import record, scripted  # noqa: F401

PAPER = {
    "title": "Checks",
    "abstract": "Agreement rose from 0.65 to 0.87 (p < 0.05) in 1.2 million answers. Checks "
    "increased cost by 8.5% and reduced errors by 41.5%.",
}


def numbers(text, request=""):
    return unsupported_numbers(text, [PAPER], request)


@pytest.mark.parametrize(
    "text",
    [
        # The first three were flagged in drafts from real runs.
        "Agreement \u2191 0.22 (0.65\u21920.87)",
        "**Word Count**: 511 (within the 400-600 word target).",
        "A summary of 450 words",
        "Agreement rose by 0.22 (from 0.65 to 0.87)",
        "1,200,000 answers",
        "1.2 million answers",
        "Accuracy of 87%",
        "GPT-4, COVID-19 and a 12-fold split",
        "Published 2024-11-25, revised November 28, 2025",
        "As shown in [12] and [13, 14]",
        "A rise of 8.5 percentage points",
    ],
)
def test_supported_numbers_pass(text):
    assert numbers(text) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Agreement rose by 0.32 (0.65\u21920.87)", ["0.32"]),
        ("Errors fell by 15-30%", ["15", "30"]),
        ("Errors fell by 5%", ["5"]),  # The 0.05 in the abstract is a p-value.
        ("Errors fell by 100 in all (90 + 10)", ["100", "90"]),
        ("One hundred and twenty teams took part", ["120"]),
        ("2.4 million answers", ["2400000"]),
        ("Sum: 5% (1 / 0)", ["5"]),
        ("Version 1.2.3 of 1,23,4 tools", ["1,23,4"]),
    ],
)
def test_unsupported_numbers_are_listed(text, expected):
    assert numbers(text) == expected


def test_numbers_from_the_request_are_supported():
    assert numbers("The target of 350 teams", "Can 350 teams use it?") == []


@pytest.mark.parametrize(
    "text",
    [
        "Checks increased cost by 8.5% and reduced errors by 41.5%.",
        "Checks not only reduced errors by 41.5%.",
        "Without checks, errors were 41.5% higher.",
        "Our assessment: errors raised by 41.5% would be a concern.",
        "Checks changed errors by 41.5%.",
    ],
)
def test_agreeing_or_unclear_directions_pass(text):
    assert reversed_findings(text, [PAPER]) == []


def test_a_direction_two_papers_disagree_on_passes():
    other = {"title": "Other", "abstract": "Checks increased errors by 41.5%."}
    assert reversed_findings("Checks increased errors by 41.5%.", [PAPER, other]) == []


def test_a_reversal_next_to_a_correct_finding_is_found():
    text = "Checks increased cost by 8.5% and increased errors by 41.5%."
    assert reversed_findings(text, [PAPER]) == ["increased errors by 41.5%"]


@pytest.mark.parametrize(
    "text",
    [
        # Both were flagged in drafts from real runs.
        "Pipelines provide stronger guarantees against manipulation at higher cost.",
        "It suits systems where quantitative guarantees are unavailable.",
        "# Can checks eliminate all errors",
        "Checks may prevent every error.",
    ],
)
def test_ordinary_wording_is_not_an_exaggeration(text):
    assert exaggerations(text, [PAPER]) == []


def test_an_absolute_claim_the_abstract_makes_is_allowed():
    paper = {"title": "Proof", "abstract": "The method eliminates all errors of this type."}
    assert exaggerations("The method eliminates all errors.", [paper]) == []
    assert exaggerations("The method eliminates all errors.", [PAPER]) != []


def test_a_person_may_reword_a_finding_but_not_change_its_number(record):  # noqa: F811
    research = StubResearch(abstract="Checks reduced errors by 41.5%.")
    runtime = record(scripted(), research)
    task_id = runtime.run("Investigate", require_approval=True)["task_id"]
    with pytest.raises(ValueError):
        runtime.decide(task_id, Decision(action="edit", text=f"Errors fell 51.5% ({REAL_DOI})."))
    edit = Decision(action="edit", text=f"Checks always work ({REAL_DOI}).")
    assert runtime.decide(task_id, edit)["status"] == "completed"


# Shares, small counts, reversals without a number, and hype.


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Errors fell in nine out of ten teams", ["9 out of 10"]),
        ("A quarter of teams agreed", ["a quarter"]),
        ("Two-thirds of answers agreed", []),
        ("More than half of the errors remained", []),  # 58.5% remained, which is more than half.
        ("Fewer than half of the errors were removed", []),
        ("Agreement reached 87%, almost nine in ten answers", []),
        ("Half of the teams left", ["half"]),
        ("The latter half of the paper", []),
        ("Two of the 3 papers agree", []),
        ("In 5 of 2024's studies", []),
        ("Tested with five teams", ["5"]),
        ("Tested with two teams", []),  # Too often a correct description.
        ("This compares five approaches", []),
        ("Tested on five large open models", ["5"]),
        ("We found 1 paper", []),
        ("We found 6 papers", ["6"]),
    ],
)
def test_shares_and_small_counts(text, expected):
    assert numbers(text) == expected


def test_a_share_or_count_the_abstract_gives_is_supported():
    abstract = "Five teams took part. Errors fell in nine out of ten tasks and half of the teams."
    paper = {"title": "T", "abstract": abstract}
    text = "Errors fell in 9 of 10 tasks, for half of the 5 teams."
    assert unsupported_numbers(text, [paper], "") == []


@pytest.mark.parametrize(
    "text",
    [
        "Errors rose when checks were switched off.",
        "Checks reduced errors at a higher cost.",
        "Checks may increase errors.",
        "Lower error rates were seen.",
        "Accuracy increased.",  # The abstract does not mention accuracy.
        "Our assessment: checks increase errors for beginners.",
    ],
)
def test_effects_that_agree_or_are_unclear_pass(text):
    assert reversed_findings(text, [PAPER]) == []


def test_an_effect_reversed_without_a_number_is_found():
    assert reversed_findings("Checks made errors more common.", [PAPER]) != []
    assert reversed_findings("Checks lowered cost.", [PAPER]) != []


def test_an_effect_two_papers_disagree_on_passes():
    other = {"title": "Other", "abstract": "Checks increased errors in long texts."}
    assert reversed_findings("Checks increased errors.", [PAPER, other]) == []


def test_hype_the_abstract_uses_is_allowed():
    paper = {"title": "A groundbreaking method", "abstract": "It works."}
    assert exaggerations("This groundbreaking method works.", [paper]) == []
    assert exaggerations("This groundbreaking method works.", [PAPER]) != []
