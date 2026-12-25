"""A scripted model and paper, so demos and fault tests run the real workflow offline."""

from collections.abc import Sequence
from typing import Any

from app.config import Settings
from llm.base import LLMExecutionMetadata, LLMResult
from orchestration.graph import WorkflowRuntime, build_workflow
from research.crossref import ResearchRetrievalError
from tools.registry import build_default_registry

DOI = "10.5555/demo-paper"
ABSTRACT = "Adding automatic checks reduced errors by 41.5% in our tests."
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
    "final": f"Adding checks cut errors by 41.5% ({DOI}).",
    "reviewer": {"decision": "APPROVED", "feedback": "Matches the abstract."},
}


class ScriptedModel:
    """Gives fixed replies. ``replies`` queues others for an agent; an exception is raised.

    The scripted reviewer approves everything, so only AgentHelm's own checks can object.
    """

    provider_name = "scripted"
    model_name = "scripted"

    def __init__(
        self,
        replies: dict[str, list[Any]] | None = None,
        *,
        crash_on: int | None = None,
        tokens: int | None = None,
    ) -> None:
        self.calls: list[str] = []
        self.replies = {name: list(queue) for name, queue in (replies or {}).items()}
        self.tokens = tokens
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
        role = agent_name
        if agent_name == "supervisor":
            role = "plan" if response_schema else "final"
        queue = self.replies.get(role)
        reply = queue.pop(0) if queue else REPLIES[role]
        if isinstance(reply, BaseException):
            raise reply
        return LLMResult(
            content=response_schema.model_validate(reply) if response_schema else reply,
            metadata=LLMExecutionMetadata(
                provider=self.provider_name,
                model=self.model_name,
                agent_name=agent_name,
                total_tokens=self.tokens,
            ),
        )


class ScriptedPaper:
    name = "scripted"

    def __init__(self, abstract: str = ABSTRACT, failures: int = 0, found: bool = True) -> None:
        self.abstract = abstract
        self.failures = failures
        self.found = found

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        del query, limit
        if self.failures:
            self.failures -= 1
            raise ResearchRetrievalError("The search service did not answer.")
        if not self.found:
            return []
        return [
            {
                "doi": DOI,
                "title": "An invented paper for this demo",
                "authors": ["Demo Author"],
                "published": "2026",
                "url": f"https://doi.org/{DOI}",
                "abstract": self.abstract,
            }
        ]


def runtime_for(model: Any, folder: str, research: Any = None, **overrides: Any) -> WorkflowRuntime:
    settings = Settings(_env_file=None, mock_mode=True).model_copy(
        update={"mock_mode": False, "run_store_dir": folder, **overrides}
    )
    return build_workflow(
        settings,
        build_default_registry(settings),
        llm_provider=model,
        research_provider=research or ScriptedPaper(),
    )
