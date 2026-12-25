"""Run the workflow safely in mock mode or explicitly opt into configured Groq."""

import argparse

from app.config import Settings
from app.logging_config import configure_logging
from examples import allow_any_character
from orchestration.graph import RunNotResumable, build_workflow
from orchestration.tracing import configure_tracing
from tools.registry import build_default_registry


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", help="send requests using configured live Groq settings"
    )
    parser.add_argument("--resume", metavar="TASK_ID", help="continue a saved live run")
    args = parser.parse_args()
    if args.resume and not args.live:
        parser.error("--resume needs --live, because only live runs are saved")
    if args.live:
        settings = Settings()
        if settings.mock_mode or settings.llm_provider != "groq":
            parser.error("--live requires AGENTHELM_MOCK_MODE=false and LLM_PROVIDER=groq")
    else:
        settings = Settings(mock_mode=True)

    allow_any_character()
    configure_logging("INFO")
    configure_tracing()
    runtime = build_workflow(settings, build_default_registry(settings))
    if args.resume:
        try:
            result = runtime.resume(args.resume)
        except (KeyError, RunNotResumable):
            raise SystemExit("That run is unknown, still running, or already completed.") from None
    else:
        result = runtime.run(
            "Research approaches to improving LLM application reliability, compare them, "
            "and prepare a technical summary."
        )
    if result["status"] == "awaiting_approval":
        print(result["pending_answer"])
        print(
            f"\nNot published yet. Decide with: python -m examples.decide_run {result['task_id']}"
        )
        return
    if result["status"] != "completed":
        hint = f" Continue with --live --resume {result['task_id']}" if args.live else ""
        raise SystemExit(f"Workflow failed: {result.get('error')}{hint}")
    print(result["final_response"])
    print(f"Completed with {len(result.get('llm_executions', []))} model steps.")


if __name__ == "__main__":
    main()
