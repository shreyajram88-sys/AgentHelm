"""Run the workflow safely in mock mode or explicitly opt into configured Groq."""

import argparse
import logging

from app.config import Settings
from orchestration.graph import build_workflow
from tools.registry import build_default_registry


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", help="send requests using configured live Groq settings"
    )
    args = parser.parse_args()
    if args.live:
        settings = Settings()
        if settings.mock_mode or settings.llm_provider != "groq":
            parser.error("--live requires AGENTHELM_MOCK_MODE=false and LLM_PROVIDER=groq")
    else:
        settings = Settings(mock_mode=True)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    runtime = build_workflow(settings, build_default_registry(settings))
    result = runtime.run(
        "Research approaches to improving LLM application reliability, compare them, "
        "and prepare a technical summary."
    )
    if result["status"] != "completed":
        raise SystemExit(f"Workflow failed: {result.get('error')}")
    print(result["final_response"])
    print(f"Completed with {len(result.get('llm_executions', []))} model steps.")


if __name__ == "__main__":
    main()
