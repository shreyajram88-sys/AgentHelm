"""Run the complete mock-mode workflow without credentials."""

import logging

from app.config import Settings
from orchestration.graph import build_workflow
from tools.registry import build_default_registry


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    settings = Settings(mock_mode=True, require_approval=False)
    runtime = build_workflow(settings, build_default_registry(settings))
    request = (
        "Research three approaches to improving LLM application reliability, compare their "
        "advantages and disadvantages, and prepare a technical summary."
    )
    print("[Supervisor] Planning and validating the request...")
    result = runtime.run(request)
    for subtask in result.get("subtasks", []):
        print(
            f"[{subtask.assigned_specialist.value}] {subtask.description} -> {subtask.status.value}"
        )
    for feedback in result.get("reviewer_feedback", []):
        print(f"[Reviewer] {feedback.decision.value}: {feedback.feedback}")
    if result["status"] != "completed":
        raise SystemExit(f"Workflow failed: {result.get('error')}")
    print("\n" + result["final_response"])


if __name__ == "__main__":
    main()
