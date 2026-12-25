"""Change one reply in a recorded run and compare the results, with no key or network.

Without --step, lists the recorded steps.
"""

import argparse

from examples import allow_any_character
from examples.replay_run import describe
from orchestration.replay import Recheck, ReplayError, fork, list_steps


def _show(name: str, report: Recheck) -> None:
    result = report.result
    published = result["status"] == "completed"
    print(f"\n{name}: {'completed' if published else 'not published'}")
    if published:
        print(result["final_response"])
        return
    if reviews := result["reviewer_feedback"]:
        print(f"Last review: {reviews[-1].decision.value}: {reviews[-1].feedback}")
    print(report.stopped or result["error"])


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("task_id", help="ID of the run, which is also its file name")
    parser.add_argument("--runs", default="runs", help="folder holding the recordings")
    parser.add_argument("--step", type=int, help="number of the step whose reply to change")
    parser.add_argument("--find", help="text to replace in that reply")
    parser.add_argument("--replace", help="text to put in its place")
    args = parser.parse_args(arguments)
    change = (args.step, args.find, args.replace)
    if any(value is not None for value in change) and None in change:
        parser.error("--step, --find and --replace must be given together")
    allow_any_character()
    try:
        if args.step is None:
            for step in list_steps(args.runs, args.task_id):
                print(f"{step.number}. {step.label}: {step.preview}")
            return
        result = fork(args.runs, args.task_id, *change)
    except ReplayError as exc:
        raise SystemExit(str(exc)) from None

    print(f"Changed step {args.step}: {args.find!r} became {args.replace!r}.")
    _show("BEFORE", result.before)
    _show("AFTER", result.after)
    if result.after.changed:
        print(
            f"\nLater steps that reused old replies: {describe(result.after.changed)}. "
            "A model might have answered these differently."
        )
    print("\nCompared with 0 API requests.")


if __name__ == "__main__":
    main()
