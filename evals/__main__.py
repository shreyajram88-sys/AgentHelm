"""Run every fault test offline and compare the results with the published ones."""

import argparse
import logging
from pathlib import Path

from evals.scenarios import Result, run_all
from examples import allow_any_character

PUBLISHED = Path(__file__).parent.parent / "docs" / "evals.md"
INTRO = """# Fault tests

`python -m evals` gives AgentHelm problems on purpose and checks what it does. It needs no key and
no network. `python -m evals --write` updates this page.

The workflow, checks, limits and resume are the real ones. The model's replies and the paper are
scripted, and **the scripted reviewer approves everything**, so these results show only what
AgentHelm's own code catches. They do not measure how good a real model's answers are.

The wordings were written before the rules that check them. Some good ones and drafts from earlier
live runs were then used to remove false alarms, so expect lower scores on text not seen before.
"""


def _group_table(results: list[Result]) -> list[str]:
    groups = list(dict.fromkeys(item.scenario.group for item in results))
    lines = ["| Group | Handled |", "|---|---|"]
    for group in groups:
        items = [item for item in results if item.scenario.group == group]
        lines.append(f"| {group} | {sum(item.handled for item in items)} of {len(items)} |")
    total = sum(item.handled for item in results)
    return [*lines, f"| **All** | **{total} of {len(results)}** |"]


def report(results: list[Result]) -> str:
    lines = [INTRO, "## Summary", "", *_group_table(results), ""]
    lines += [
        "For good answers and wordings, handled means published unchanged at the first attempt.",
        "",
        "## Every test",
        "",
        "| Group | Problem | Result | Model calls |",
        "|---|---|---|---|",
    ]
    for item in results:
        outcome = "Handled" if item.handled else "**Not handled**"
        lines.append(f"| {item.scenario.group} | {item.scenario.name} | {outcome} | {item.calls} |")
    return "\n".join(lines) + "\n"


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help=f"update docs/{PUBLISHED.name}")
    args = parser.parse_args(arguments)
    allow_any_character()
    logging.disable(logging.CRITICAL)  # The faults are intended, so their logs are noise.
    try:
        results = run_all()
    finally:
        logging.disable(logging.NOTSET)
    for item in results:
        note = "" if item.handled else "  (known gap)" if item.as_expected else "  (UNEXPECTED)"
        mark = "handled    " if item.handled else "NOT HANDLED"
        print(f"{mark}  {item.scenario.group}: {item.scenario.name}{note}")
    print("\n" + "\n".join(_group_table(results)))
    if args.write:
        PUBLISHED.write_text(report(results), encoding="utf-8", newline="\n")
    changed = [item for item in results if not item.as_expected]
    if changed:
        print(f"\n{len(changed)} results differ from what is published.")
        raise SystemExit(1)
    print("\nEvery result is as published, with 0 API requests.")


if __name__ == "__main__":
    main()
