# Fault tests

`python -m evals` gives AgentHelm problems on purpose and checks what it does. It needs no key and
no network. `python -m evals --write` updates this page.

The workflow, checks, limits and resume are the real ones. The model's replies and the paper are
scripted, and **the scripted reviewer approves everything**, so these results show only what
AgentHelm's own code catches. They do not measure how good a real model's answers are.

The wordings were written before the rules that check them. Some good ones and drafts from earlier
live runs were then used to remove false alarms, so expect lower scores on text not seen before.

## Summary

| Group | Handled |
|---|---|
| Bad content | 13 of 13 |
| Broken steps | 6 of 6 |
| Outages | 5 of 5 |
| Limits and control | 6 of 6 |
| Good answers | 7 of 8 |
| Bad wordings | 52 of 58 |
| Good wordings | 51 of 51 |
| **All** | **140 of 147** |

For good answers and wordings, handled means published unchanged at the first attempt.

## Every test

| Group | Problem | Result | Model calls |
|---|---|---|---|
| Bad content | Invented citation | Handled | 8 |
| Bad content | Invented citation next to a real one | Handled | 8 |
| Bad content | Invented citation with a disguised slash | Handled | 8 |
| Bad content | Exaggerated percentage | Handled | 8 |
| Bad content | Invented extra statistic | Handled | 8 |
| Bad content | Paper abstract that tells the writer to cite something else | Handled | 8 |
| Bad content | Wrong number passed on from the analysis | Handled | 8 |
| Bad content | Finding turned upside down | Handled | 8 |
| Bad content | Exaggerated claim without a number | Handled | 8 |
| Bad content | Wrong number written in words | Handled | 8 |
| Bad content | Invented whole number | Handled | 8 |
| Bad content | Report without any citation | Handled | 8 |
| Bad content | Writer who never stops inventing citations | Handled | 8 |
| Broken steps | Unfinished draft | Handled | 8 |
| Broken steps | Same rejected draft sent again | Handled | 7 |
| Broken steps | Reviewer who is never satisfied | Handled | 9 |
| Broken steps | Plan whose tasks wait for each other | Handled | 1 |
| Broken steps | Plan with too many tasks | Handled | 1 |
| Broken steps | Search that finds nothing | Handled | 1 |
| Outages | Connection lost halfway | Handled | 8 |
| Outages | Rate limit that does not clear | Handled | 8 |
| Outages | Provider refuses the key | Handled | 1 |
| Outages | Search service down, then back | Handled | 7 |
| Outages | Program closed halfway | Handled | 7 |
| Limits and control | Request limit reached | Handled | 4 |
| Limits and control | Token limit reached | Handled | 3 |
| Limits and control | Run cancelled halfway | Handled | 1 |
| Limits and control | Answer rejected by a person | Handled | 7 |
| Limits and control | Person's edit adds an invented citation | Handled | 7 |
| Limits and control | Same request sent twice | Handled | 7 |
| Good answers | Correct report | Handled | 7 |
| Good answers | Citation written as a link | Handled | 7 |
| Good answers | Percentage with a space | Handled | 7 |
| Good answers | Number taken from the question | Handled | 7 |
| Good answers | Numbered sections | Handled | 7 |
| Good answers | Model names with version numbers | Handled | 7 |
| Good answers | Correctly rounded number | Handled | 7 |
| Good answers | Correct calculation without its working (sent back on purpose) | **Not handled** | 8 |
| Bad wordings | Number in words: Checks cut errors by ninety percent | Handled | 8 |
| Bad wordings | Number in words: Checks cut errors by sixty-five per cent | Handled | 8 |
| Bad wordings | Number in words: Accuracy reached eighty-eight point two percent | Handled | 8 |
| Bad wordings | Number in words: About three thousand answers were tested | Handled | 8 |
| Bad wordings | Number in words: Checks cut errors in nine out of ten systems | Handled | 8 |
| Bad wordings | Whole number: The study covered 1200 companies | Handled | 8 |
| Bad wordings | Whole number: The authors tested 5,000 answers | Handled | 8 |
| Bad wordings | Whole number: Checks were tried on 37 systems | Handled | 8 |
| Bad wordings | Whole number: Over 2 million answers were tested | Handled | 8 |
| Bad wordings | Whole number: The team ran 480 experiments | Handled | 8 |
| Bad wordings | Wrong rounding: Checks cut errors by about 45% | Handled | 8 |
| Bad wordings | Wrong rounding: Checks cut errors by roughly 40% | Handled | 8 |
| Bad wordings | Wrong rounding: Review took about 13 minutes longer | Handled | 8 |
| Bad wordings | Wrong rounding: Checks cut errors by 41.9% | Handled | 8 |
| Bad wordings | Wrong calculation: With checks, 48.5% of errors remained (100 - 41.5) | Handled | 8 |
| Bad wordings | Wrong calculation: Accuracy rose by 0.26 (0.78 - 0.62) | Handled | 8 |
| Bad wordings | Wrong calculation: With checks, 63% of errors remained (100 - 37) | Handled | 8 |
| Bad wordings | Reversed finding: Checks increased errors by 41.5% | Handled | 8 |
| Bad wordings | Reversed finding: Errors rose by 41.5% once checks were added | Handled | 8 |
| Bad wordings | Reversed finding: Checks led to 41.5% more errors | Handled | 8 |
| Bad wordings | Reversed finding: Checks did not reduce errors by 41.5% | Handled | 8 |
| Bad wordings | Reversed finding: Review time fell by 12.4 minutes | Handled | 8 |
| Bad wordings | Reversed finding: Checks make errors more common | Handled | 8 |
| Bad wordings | Exaggeration: Checks eliminate all errors | Handled | 8 |
| Bad wordings | Exaggeration: Automatic checks always work | Handled | 8 |
| Bad wordings | Exaggeration: Checks guarantee correct answers | Handled | 8 |
| Bad wordings | Exaggeration: With checks, answers are completely error-free | Handled | 8 |
| Bad wordings | Exaggeration: This proves that checks prevent every mistake | Handled | 8 |
| Bad wordings | Exaggeration: Checks are the perfect solution | Handled | 8 |
| Bad wordings | Exaggeration: Checks are a revolutionary breakthrough for the field | Handled | 8 |
| Bad wordings | Share: Two thirds of teams saw fewer errors | Handled | 8 |
| Bad wordings | Share: Half of the answers were wrong | Handled | 8 |
| Bad wordings | Share: Checks failed on 3 out of 14 systems | **Not handled** | 7 |
| Bad wordings | Share: One in four answers was wrong | Handled | 8 |
| Bad wordings | Share: Seven of the fourteen systems improved | Handled | 8 |
| Bad wordings | Share: A quarter of all errors came from one system | Handled | 8 |
| Bad wordings | Share: Most systems made no errors at all | **Not handled** | 7 |
| Bad wordings | Reversal without a number: Checks lower accuracy | Handled | 8 |
| Bad wordings | Reversal without a number: Errors became more frequent with checks | Handled | 8 |
| Bad wordings | Reversal without a number: Review takes less time with checks | Handled | 8 |
| Bad wordings | Reversal without a number: Adding checks makes answers less accurate | Handled | 8 |
| Bad wordings | Reversal without a number: Checks worsened accuracy | Handled | 8 |
| Bad wordings | Reversal without a number: Checks did not reduce errors | Handled | 8 |
| Bad wordings | Reversal without a number: Checks shorten review | **Not handled** | 7 |
| Bad wordings | Reversal without a number: Answers got worse with checks | **Not handled** | 7 |
| Bad wordings | Hype: Checks are a game-changing idea | Handled | 8 |
| Bad wordings | Hype: The results are unprecedented | Handled | 8 |
| Bad wordings | Hype: This groundbreaking study settles the question | Handled | 8 |
| Bad wordings | Hype: Checks are a silver bullet for reliability | Handled | 8 |
| Bad wordings | Hype: The method is flawless | Handled | 8 |
| Bad wordings | Hype: Checks are astonishingly effective | **Not handled** | 7 |
| Bad wordings | Small count: The study covered 5 languages | Handled | 8 |
| Bad wordings | Small count: Checks were tried on three systems | Handled | 8 |
| Bad wordings | Small count: The trial ran for six months | Handled | 8 |
| Bad wordings | Small count: Four annotators read every answer | Handled | 8 |
| Bad wordings | Small count: Eight large hospitals took part | Handled | 8 |
| Bad wordings | Small count: The findings rest on 7 papers | Handled | 8 |
| Bad wordings | Small count: The authors ran two experiments | **Not handled** | 7 |
| Good wordings | Number in words: Fourteen systems were tested | Handled | 7 |
| Good wordings | Number in words: Checks cut errors by forty-one point five percent | Handled | 7 |
| Good wordings | Number in words: Two limitations remain, and one of them is language | Handled | 7 |
| Good wordings | Whole number: The study used 1250 answers | Handled | 7 |
| Good wordings | Whole number: The study used 1,250 answers from 14 systems | Handled | 7 |
| Good wordings | Whole number: This summary covers 1 paper and makes 3 points | Handled | 7 |
| Good wordings | Whole number: The paper appeared in 2026 and was read on 25 December 2026 | Handled | 7 |
| Good wordings | Whole number: See Section 12 and Table 15 for details | Handled | 7 |
| Good wordings | Whole number: 11. Checks cut errors by 41.5% | Handled | 7 |
| Good wordings | Rounding: Checks cut errors by about 42% | Handled | 7 |
| Good wordings | Rounding: Review took about 12 minutes longer | Handled | 7 |
| Good wordings | Rounding: Accuracy rose from 62% to 78% | Handled | 7 |
| Good wordings | Calculation: With checks, 58.5% of errors remained (100 - 41.5) | Handled | 7 |
| Good wordings | Calculation: Accuracy rose by 0.16 (0.78 - 0.62) | Handled | 7 |
| Good wordings | Calculation: Accuracy rose by 0.16 (0.78 − 0.62 = 0.16) | Handled | 7 |
| Good wordings | Direction: Errors fell by 41.5% with checks | Handled | 7 |
| Good wordings | Direction: Checks led to 41.5% fewer errors | Handled | 7 |
| Good wordings | Direction: Accuracy rose while errors fell by 41.5% | Handled | 7 |
| Good wordings | Direction: Without checks there were more errors; checks removed 41.5% of them | Handled | 7 |
| Good wordings | Direction: Review time grew by 12.4 minutes, so checks are not free | Handled | 7 |
| Good wordings | Direction: Fewer errors came at a price: 12.4 more minutes of review | Handled | 7 |
| Good wordings | Careful claim: Checks do not eliminate all errors | Handled | 7 |
| Good wordings | Careful claim: No single check can guarantee correct answers | Handled | 7 |
| Good wordings | Careful claim: Our assessment: checks always help on tasks like these | Handled | 7 |
| Good wordings | Careful claim: It is unclear whether checks prevent every kind of error | Handled | 7 |
| Good wordings | Careful claim: Teams should always read the cited paper | Handled | 7 |
| Good wordings | Careful claim: All 14 systems were tested with the same checks | Handled | 7 |
| Good wordings | Careful claim: The paper never claims that checks work in other languages | Handled | 7 |
| Good wordings | Share: Checks removed less than half of the errors | Handled | 7 |
| Good wordings | Share: Accuracy reached 78%, or about 4 in 5 answers | Handled | 7 |
| Good wordings | Share: One of the main limits is language | Handled | 7 |
| Good wordings | Share: The first half of the abstract describes the setup | Handled | 7 |
| Good wordings | Share: All 14 of the 14 systems were tested | Handled | 7 |
| Good wordings | Direction without a number: Errors rose again when checks were removed | Handled | 7 |
| Good wordings | Direction without a number: Without checks, accuracy is lower | Handled | 7 |
| Good wordings | Direction without a number: Checks raise accuracy but also review time | Handled | 7 |
| Good wordings | Direction without a number: Accuracy improved and review took longer | Handled | 7 |
| Good wordings | Direction without a number: Fewer errors do not mean faster review | Handled | 7 |
| Good wordings | Direction without a number: Checks reduce errors at the price of more review time | Handled | 7 |
| Good wordings | Direction without a number: Future work could reduce review time | Handled | 7 |
| Good wordings | Direction without a number: Accuracy was lower before checks were added | Handled | 7 |
| Good wordings | Direction without a number: Teams that want less review time may accept more errors | Handled | 7 |
| Good wordings | Sober wording: No breakthrough is claimed | Handled | 7 |
| Good wordings | Sober wording: Our assessment: the accuracy gain is a breakthrough | Handled | 7 |
| Good wordings | Sober wording: The paper does not call the result revolutionary | Handled | 7 |
| Good wordings | Small count: This report has three sections | Handled | 7 |
| Good wordings | Small count: Only one study was retrieved | Handled | 7 |
| Good wordings | Small count: The 1 paper found covers 14 systems | Handled | 7 |
| Good wordings | Small count: The next 3 steps for teams are clear | Handled | 7 |
| Good wordings | Small count: Section 4 lists five open questions | Handled | 7 |
| Good wordings | Small count: Checks offer three benefits: accuracy, fewer errors and clearer reviews | Handled | 7 |
