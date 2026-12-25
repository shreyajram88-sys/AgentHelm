"""Show AgentHelm catching a fake citation, a made-up number and a crash.

The workflow, checks, recording and resume are the real ones. The model replies and the paper are
scripted for this demo, so it needs no key and no network, and says nothing about a real paper.
"""

import tempfile
from collections.abc import Sequence
from typing import Any

from app.config import Settings
from examples import allow_any_character
from examples.fork_run import show
from llm.base import LLMExecutionMetadata, LLMResult
from orchestration.graph import WorkflowRuntime, build_workflow
from orchestration.replay import Fork, fork
from tools.registry import build_default_registry

DOI = "10.5555/demo-paper"
WRITING_STEP = 7
REPLIES: dict[str, Any] = {
    "plan": {
        "subtasks": [
            {
                "task_id": name,
                "description": description,
                "assigned_specialist": specialist,
                "expected_output": output,
                "search_query": "language model reliability evaluation" if name == "T1" else "",
                "dependencies": needs,
            }
            for name, description, specialist, output, needs in (
                ("T1", "Find a paper on reliability", "research", "A paper", []),
                ("T2", "Analyse its result", "analysis", "A comparison", ["T1"]),
                ("T3", "Write a summary", "writing", "A short report", ["T1", "T2"]),
            )
        ]
    },
    "research": {"content": "One paper fits the task.", "sources": [DOI]},
    "analysis": {"content": f"Comparison: errors fell by 41.5% with checks ({DOI})."},
    "writing": {"content": f"# Report\n\nAdding checks cut errors by 41.5% ({DOI})."},
    "reviewer": {"decision": "APPROVED", "feedback": "Matches the abstract."},
}


class ScriptedModel:
    provider_name = "scripted"
    model_name = "scripted"

    def __init__(self, crash_on: int | None = None) -> None:
        self.calls: list[str] = []
        self.crash_on = crash_on

    def generate(
        self,
        messages: Sequence[Any],
        *,
        agent_name: str,
        response_schema: Any = None,
        mock_response: Any = None,
    ) -> LLMResult:
        del messages, mock_response
        if len(self.calls) + 1 == self.crash_on:
            raise KeyboardInterrupt  # What closing the program looks like to the workflow.
        self.calls.append(agent_name)
        reply = REPLIES["plan" if agent_name == "supervisor" else agent_name]
        return LLMResult(
            content=response_schema.model_validate(reply),
            metadata=LLMExecutionMetadata(
                provider=self.provider_name, model=self.model_name, agent_name=agent_name
            ),
        )


class ScriptedPaper:
    name = "scripted"

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        del query, limit
        return [
            {
                "doi": DOI,
                "title": "An invented paper for this demo",
                "authors": ["Demo Author"],
                "published": "2026",
                "url": f"https://doi.org/{DOI}",
                "abstract": "Adding automatic checks reduced errors by 41.5% in our tests.",
            }
        ]


def _runtime(model: ScriptedModel, folder: str) -> WorkflowRuntime:
    settings = Settings(_env_file=None, mock_mode=True).model_copy(
        update={"mock_mode": False, "run_store_dir": folder}
    )
    return build_workflow(
        settings,
        build_default_registry(settings),
        llm_provider=model,
        research_provider=ScriptedPaper(),
    )


def _was_caught(result: Fork, bad_text: str) -> bool:
    after = result.after.result
    reviews = " ".join(item.feedback for item in after["reviewer_feedback"])
    return bad_text in reviews and bad_text not in after["final_response"]


def main() -> None:
    allow_any_character()
    print("Model replies and the paper are scripted; the workflow and its checks are real.\n")
    passed = 0
    with tempfile.TemporaryDirectory() as folder:
        model = ScriptedModel()
        good = _runtime(model, folder).run("Do automatic checks make AI answers more reliable?")
        print(f"A normal run: {good['status']}\n\n{good['final_response']}\n")

        for title, old, new in (
            ("1. The writer invents a citation", DOI, "10.9999/invented"),
            ("2. The writer exaggerates a result", "41.5", "95.5"),
        ):
            print(f"{title}: {old} becomes {new}")
            result = fork(folder, good["task_id"], WRITING_STEP, old, new)
            show(result)
            print()
            passed += _was_caught(result, new)

        print("3. The program is closed halfway through")
        crashing = ScriptedModel(crash_on=6)
        try:
            _runtime(crashing, folder).run("Do automatic checks help?", "crashed-run")
        except KeyboardInterrupt:
            print(f"Stopped after {len(crashing.calls)} finished steps.")
        fresh = ScriptedModel()
        resumed = _runtime(fresh, folder).resume("crashed-run")
        repeated = len(crashing.calls) + len(fresh.calls) - len(model.calls)
        print(f"Resumed: {resumed['status']}, {repeated} finished steps repeated.\n")
        passed += resumed["status"] == "completed" and repeated == 0

    print(f"{passed} of 3 problems handled, with 0 API requests.")
    if passed != 3:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
