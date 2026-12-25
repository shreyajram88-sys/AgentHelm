"""Show a recorded live run again, with no API key and no network requests."""

import argparse

from examples import allow_any_character
from orchestration.replay import ReplayError, replay_run
from orchestration.run_store import RunStore


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task_id", help="ID of the run, which is also its file name")
    parser.add_argument("--runs", default="runs", help="folder holding the recordings")
    args = parser.parse_args(arguments)
    allow_any_character()
    try:
        result = replay_run(args.runs, args.task_id)
    except ReplayError as exc:
        raise SystemExit(str(exc)) from None

    print(f"Request: {result['user_request']}\n")
    for task in result["subtasks"]:
        print(f"[{task.assigned_specialist.value}] {task.description} -> {task.status.value}")
    for review in result["reviewer_feedback"]:
        print(f"[reviewer] {review.decision.value}: {review.feedback}")
    print("\n" + (result["final_response"] or f"The run failed: {result['error']}"))
    print(f"\nReplayed {len(result['llm_executions'])} recorded model steps with 0 API requests.")
    saved = RunStore(args.runs).load(args.task_id)
    if saved is not None:
        same = all(saved[key] == result[key] for key in ("status", "final_response", "error"))
        print("Matches the saved run." if same else "WARNING: this differs from the saved run.")


if __name__ == "__main__":
    main()
