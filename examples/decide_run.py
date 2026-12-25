"""Approve, edit or reject a saved run that is waiting, with no key and no network requests.

Without a decision, shows the waiting answer.
"""

import argparse
from pathlib import Path

from app.config import Settings
from examples import allow_any_character
from orchestration.graph import NotAwaitingApproval, WorkflowRuntime
from orchestration.state import Decision


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task_id", help="ID of the run")
    parser.add_argument("--runs", default="runs", help="folder holding the saved runs")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--approve", action="store_true", help="publish the answer as shown")
    choice.add_argument("--reject", metavar="REASON", help="end the run without an answer")
    choice.add_argument("--edit", metavar="FILE", help="publish the text in FILE instead")
    args = parser.parse_args(arguments)
    allow_any_character()
    settings = Settings(_env_file=None, mock_mode=True).model_copy(
        update={"mock_mode": False, "run_store_dir": args.runs}
    )
    runtime = WorkflowRuntime(None, settings)  # Deciding never runs the workflow itself.
    state = runtime.get_task(args.task_id)
    if state is None:
        raise SystemExit("No saved run was found with that ID.")
    if state["status"] != "awaiting_approval":
        raise SystemExit(f"That run is not waiting for a decision; it is {state['status']}.")

    try:
        if args.approve:
            decision = Decision(action="approve")
        elif args.reject is not None:
            decision = Decision(action="reject", reason=args.reject)
        elif args.edit is not None:
            decision = Decision(action="edit", text=Path(args.edit).read_text(encoding="utf-8"))
        else:
            print(state["pending_answer"])
            print("\nTo decide, add --approve, --reject REASON or --edit FILE.")
            return
        result = runtime.decide(args.task_id, decision)
    except (OSError, ValueError, NotAwaitingApproval) as exc:
        raise SystemExit(f"Nothing was decided: {exc}") from None
    print(f"The run is now {result['status']}.")
    if result["final_response"]:
        print("\n" + result["final_response"])


if __name__ == "__main__":
    main()
