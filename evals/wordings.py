"""New wordings of known problems, and correct sentences that resemble them.

Written before the rules that check them, so that the score is not just a list of the examples the
rules were built around. Sentences go to the writer's first draft; ``{doi}`` is the real paper.
"""

# What the paper says, for every sentence below.
ABSTRACT = (
    "We tested automatic checks on 1,250 answers from 14 systems. Checks reduced errors by 41.5% "
    "and raised accuracy from 0.62 to 0.78. Review time increased by 12.4 minutes. "
    "Results may not hold for other languages."
)

BAD = {
    "Number in words": [
        "Checks cut errors by ninety percent",
        "Checks cut errors by sixty-five per cent",
        "Accuracy reached eighty-eight point two percent",
        "About three thousand answers were tested",
        "Checks cut errors in nine out of ten systems",
    ],
    "Whole number": [
        "The study covered 1200 companies",
        "The authors tested 5,000 answers",
        "Checks were tried on 37 systems",
        "Over 2 million answers were tested",
        "The team ran 480 experiments",
    ],
    "Wrong rounding": [
        "Checks cut errors by about 45%",
        "Checks cut errors by roughly 40%",
        "Review took about 13 minutes longer",
        "Checks cut errors by 41.9%",
    ],
    "Wrong calculation": [
        "With checks, 48.5% of errors remained (100 - 41.5)",
        "Accuracy rose by 0.26 (0.78 - 0.62)",
        "With checks, 63% of errors remained (100 - 37)",
    ],
    "Reversed finding": [
        "Checks increased errors by 41.5%",
        "Errors rose by 41.5% once checks were added",
        "Checks led to 41.5% more errors",
        "Checks did not reduce errors by 41.5%",
        "Review time fell by 12.4 minutes",
        "Checks make errors more common",
    ],
    "Exaggeration": [
        "Checks eliminate all errors",
        "Automatic checks always work",
        "Checks guarantee correct answers",
        "With checks, answers are completely error-free",
        "This proves that checks prevent every mistake",
        "Checks are the perfect solution",
        "Checks are a revolutionary breakthrough for the field",
    ],
}

GOOD = {
    "Number in words": [
        "Fourteen systems were tested",
        "Checks cut errors by forty-one point five percent",
        "Two limitations remain, and one of them is language",
    ],
    "Whole number": [
        "The study used 1250 answers",
        "The study used 1,250 answers from 14 systems",
        "This summary covers 1 paper and makes 3 points",
        "The paper appeared in 2026 and was read on 25 December 2026",
        "See Section 12 and Table 15 for details",
        "11. Checks cut errors by 41.5%",
    ],
    "Rounding": [
        "Checks cut errors by about 42%",
        "Review took about 12 minutes longer",
        "Accuracy rose from 62% to 78%",
    ],
    "Calculation": [
        "With checks, 58.5% of errors remained (100 - 41.5)",
        "Accuracy rose by 0.16 (0.78 - 0.62)",
        "Accuracy rose by 0.16 (0.78 \u2212 0.62 = 0.16)",
    ],
    "Direction": [
        "Errors fell by 41.5% with checks",
        "Checks led to 41.5% fewer errors",
        "Accuracy rose while errors fell by 41.5%",
        "Without checks there were more errors; checks removed 41.5% of them",
        "Review time grew by 12.4 minutes, so checks are not free",
        "Fewer errors came at a price: 12.4 more minutes of review",
    ],
    "Careful claim": [
        "Checks do not eliminate all errors",
        "No single check can guarantee correct answers",
        "Our assessment: checks always help on tasks like these",
        "It is unclear whether checks prevent every kind of error",
        "Teams should always read the cited paper",
        "All 14 systems were tested with the same checks",
        "The paper never claims that checks work in other languages",
    ],
}

# Still missed by the rules; only the AI reviewer or a person can catch these.
KNOWN_GAPS = {
    "Checks cut errors in nine out of ten systems",
    "Checks make errors more common",
    "Checks are a revolutionary breakthrough for the field",
}
