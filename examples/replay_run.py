"""Show a recorded live run again, with no API key and no network requests."""

import argparse

from examples import allow_any_character
from orchestration.replay import ReplayError, Step, recheck, replay_run
from orchestration.run_store import RunStore


def describe(steps: list[Step]) -> str:
    return ", ".join(f"{number} ({label})" for number, label in steps)


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task_id", help="ID of the run, which is also its file name")
    parser.add_argument("--runs", default="runs", help="folder holding the recordings")
    parser.add_argument(
        "--recheck",
        action="store_true",
        help="carry on where prompts have changed, to test the current rules on old replies",
    )
    args = parser.parse_args(arguments)
    allow_any_character()
    try:
        report = recheck(args.runs, args.task_id) if args.recheck else None
        result = report.result if report else replay_run(args.runs, args.task_id)
    except ReplayError as exc:
        raise SystemExit(str(exc)) from None

    print(f"Request: {result['user_request']}\n")
    for task in result["subtasks"]:
        print(f"[{task.assigned_specialist.value}] {task.description} -> {task.status.value}")
    for review in result["reviewer_feedback"]:
        print(f"[reviewer] {review.decision.value}: {review.feedback}")
    waiting = "it is waiting for approval." if result["status"] == "awaiting_approval" else None
    failure = (report and report.stopped) or result["error"] or waiting or "it was rejected."
    print("\n" + (result["final_response"] or f"Nothing was published: {failure}"))
    print(f"\nReplayed {len(result['llm_executions'])} recorded model steps with 0 API requests.")
    if report:
        if report.changed:
            print(f"Requests that changed since the recording: {describe(report.changed)}.")
            print("Their old replies were reused, so this is not what the model would say now.")
        if report.skipped:
            print(f"Recorded steps no longer needed: {describe(report.skipped)}.")
    saved = RunStore(args.runs).load(args.task_id)
    if saved is not None:
        same = all(saved[key] == result[key] for key in ("status", "final_response", "error"))
        print("Matches the saved run." if same else "WARNING: this differs from the saved run.")


if __name__ == "__main__":
    main()
