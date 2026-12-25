"""Change one reply in a recorded run and compare the results, with no key or network.

Without --step, lists the recorded steps. With --live, steps whose requests changed are sent to
the configured model, which uses your API allowance.
"""

import argparse

from app.config import Settings
from examples import allow_any_character
from examples.replay_run import describe
from llm.factory import create_llm_provider
from orchestration.replay import Fork, LiveAnswers, Recheck, ReplayError, fork, list_steps
from research.factory import create_research_provider


def _sent_back(report: Recheck) -> list[str]:
    reviews = report.result["reviewer_feedback"]
    return [item.feedback for item in reviews if item.decision.value == "REVISION_REQUIRED"]


def _outcome(report: Recheck) -> str:
    names = {"completed": "published", "awaiting_approval": "waiting for approval"}
    return names.get(report.result["status"], "not published")


def show(result: Fork) -> None:
    """Print what the change caused; shared with the tamper demo."""
    caught = [item for item in _sent_back(result.after) if item not in _sent_back(result.before)]
    outcome = _outcome(result.after)
    if caught and outcome == "published":
        outcome = "published after a correction"
    print(f"BEFORE: {_outcome(result.before)}")
    for feedback in caught:
        print(f"Caught: {feedback}")
    print(f"AFTER: {outcome}")
    if problem := result.after.stopped or result.after.result["error"]:
        print(problem)
    if result.after.stand_in:
        print(f"(The original {result.after.stand_in} reply is standing in for a real correction.)")
    if result.after.changed:
        print(
            f"(Later steps reused old replies: {describe(result.after.changed)}. "
            "A model might have answered differently.)"
        )


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("task_id", help="ID of the run, which is also its file name")
    parser.add_argument("--runs", default="runs", help="folder holding the recordings")
    parser.add_argument("--step", type=int, help="number of the step whose reply to change")
    parser.add_argument("--find", help="text to replace in that reply")
    parser.add_argument("--replace", help="text to put in its place")
    parser.add_argument("--live", action="store_true", help="ask the real model for changed steps")
    parser.add_argument(
        "--max-requests", type=int, default=6, help="most model requests --live may make"
    )
    args = parser.parse_args(arguments)
    change = (args.step, args.find, args.replace)
    if any(value is not None for value in change) and None in change:
        parser.error("--step, --find and --replace must be given together")
    live = None
    if args.live:
        if args.step is None:
            parser.error("--live needs --step, --find and --replace")
        settings = Settings()
        if settings.mock_mode:
            parser.error("--live needs AGENTHELM_MOCK_MODE=false and a configured provider")
        live = LiveAnswers(
            create_llm_provider(settings), create_research_provider(settings), args.max_requests
        )
    allow_any_character()
    try:
        if args.step is None:
            for step in list_steps(args.runs, args.task_id):
                print(f"{step.number}. {step.label}: {step.preview}")
            return
        result = fork(args.runs, args.task_id, *change, live=live)
    except ReplayError as exc:
        raise SystemExit(str(exc)) from None

    print(f"Changed step {args.step}: {args.find!r} became {args.replace!r}.\n")
    show(result)
    print("\n" + (result.after.result["final_response"] or "No answer was published."))
    print(f"\nCompared with {live.used if live else 0} API requests.")
    if live:
        print(f"Saved as {result.after.result['task_id']}; it contains your edited reply.")


if __name__ == "__main__":
    main()
