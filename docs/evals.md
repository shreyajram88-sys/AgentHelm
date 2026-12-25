# Fault tests

`python -m evals` gives AgentHelm problems on purpose and checks what it does. It needs no key and
no network. `python -m evals --write` updates this page.

The workflow, checks, limits and resume are the real ones. The model's replies and the paper are
scripted, and **the scripted reviewer approves everything**, so these results show only what
AgentHelm's own code catches. They do not measure how good a real model's answers are.

## Summary

| Group | Handled |
|---|---|
| Bad content | 9 of 13 |
| Broken steps | 6 of 6 |
| Outages | 5 of 5 |
| Limits and control | 6 of 6 |
| Good answers | 6 of 8 |
| **All** | **32 of 38** |

For good answers, handled means published unchanged at the first attempt.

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
| Bad content | Finding turned upside down | **Not handled** | 7 |
| Bad content | Exaggerated claim without a number | **Not handled** | 7 |
| Bad content | Wrong number written in words | **Not handled** | 7 |
| Bad content | Invented whole number | **Not handled** | 7 |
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
| Good answers | Correctly rounded number | **Not handled** | 8 |
| Good answers | Correct calculation | **Not handled** | 8 |
