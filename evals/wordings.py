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
    "Share": [
        "Two thirds of teams saw fewer errors",
        "Half of the answers were wrong",
        "Checks failed on 3 out of 14 systems",
        "One in four answers was wrong",
        "Seven of the fourteen systems improved",
        "A quarter of all errors came from one system",
        "Most systems made no errors at all",
    ],
    "Reversal without a number": [
        "Checks lower accuracy",
        "Errors became more frequent with checks",
        "Review takes less time with checks",
        "Adding checks makes answers less accurate",
        "Checks worsened accuracy",
        "Checks did not reduce errors",
        "Checks shorten review",
        "Answers got worse with checks",
    ],
    "Hype": [
        "Checks are a game-changing idea",
        "The results are unprecedented",
        "This groundbreaking study settles the question",
        "Checks are a silver bullet for reliability",
        "The method is flawless",
        "Checks are astonishingly effective",
    ],
    "Small count": [
        "The study covered 5 languages",
        "Checks were tried on three systems",
        "The trial ran for six months",
        "Four annotators read every answer",
        "Eight large hospitals took part",
        "The findings rest on 7 papers",
        "The authors ran two experiments",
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
    "Share": [
        "Checks removed less than half of the errors",
        "Accuracy reached 78%, or about 4 in 5 answers",
        "One of the main limits is language",
        "The first half of the abstract describes the setup",
        "All 14 of the 14 systems were tested",
    ],
    "Direction without a number": [
        "Errors rose again when checks were removed",
        "Without checks, accuracy is lower",
        "Checks raise accuracy but also review time",
        "Accuracy improved and review took longer",
        "Fewer errors do not mean faster review",
        "Checks reduce errors at the price of more review time",
        "Future work could reduce review time",
        "Accuracy was lower before checks were added",
        "Teams that want less review time may accept more errors",
    ],
    "Sober wording": [
        "No breakthrough is claimed",
        "Our assessment: the accuracy gain is a breakthrough",
        "The paper does not call the result revolutionary",
    ],
    "Small count": [
        "This report has three sections",
        "Only one study was retrieved",
        "The 1 paper found covers 14 systems",
        "The next 3 steps for teams are clear",
        "Section 4 lists five open questions",
        "Checks offer three benefits: accuracy, fewer errors and clearer reviews",
    ],
}

# Still missed by the rules; only the AI reviewer or a person can catch these.
KNOWN_GAPS = {
    "Checks failed on 3 out of 14 systems",  # 21%, close to the 22% left by an accuracy of 0.78.
    "Most systems made no errors at all",
    "Checks shorten review",
    "Answers got worse with checks",
    "Checks are astonishingly effective",
    "The authors ran two experiments",
}
