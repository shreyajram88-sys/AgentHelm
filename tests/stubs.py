"""Stand-ins for the remote model and research service; everything else runs for real."""

import re

from app.config import Settings
from llm.base import LLMExecutionMetadata, LLMResult

REAL_DOI = "10.1000/real"
PROMPT_LIMIT = Settings(_env_file=None, mock_mode=True).llm_max_prompt_tokens


class StubResearch:
    name = "stub"

    def __init__(self, abstract="Evaluated systems made fewer errors.", count=1):
        self.abstract = abstract
        self.count = count

    def search(self, query, *, limit=5):
        return [
            {
                "doi": REAL_DOI,
                "title": f"Study of {query}",
                "authors": ["A Researcher"],
                "published": "2024",
                "url": f"https://doi.org/{REAL_DOI}",
                "abstract": self.abstract,
            }
        ] * self.count


class ScriptedLLM:
    """Replaces only the remote model; planning, agents, review and routing are real."""

    provider_name = "stub"
    model_name = "stub"

    def __init__(
        self,
        plan,
        *,
        analysis="A comparison of the evidence.",
        final=None,
        report="# Report on the evidence",
    ):
        self.replies = {
            "PlanDraft": {"subtasks": plan},
            "ReviewDraft": {"decision": "APPROVED", "feedback": "ok"},
        }
        self.analysis = analysis
        self.report = report
        self.research = {"content": report}
        self.reviews = []  # Scripted decisions; the last one repeats.
        self.finals = [] if final is None else [final]  # The last one repeats.
        self.calls = []
        self.messages = []

    def generate(self, messages, *, agent_name, response_schema=None, mock_response=None):
        self.calls.append(agent_name)
        self.messages.append(messages)
        metadata = LLMExecutionMetadata(provider="stub", model="stub", agent_name=agent_name)
        if response_schema is None:  # Only the final answer is requested as plain text.
            return LLMResult(content=self.final_for(messages[1][1]), metadata=metadata)
        if response_schema.__name__ == "ReviewDraft" and self.reviews:
            self.replies["ReviewDraft"] = self.reviews.pop(0)
        reply = self.replies.get(response_schema.__name__)
        if reply is None and agent_name == "research":
            reply = self.research
        if reply is None:
            reply = {"content": self.analysis if agent_name == "analysis" else self.report}
        return LLMResult(content=response_schema.model_validate(reply), metadata=metadata)

    def final_for(self, payload):
        if self.finals:
            return self.finals.pop(0) if len(self.finals) > 1 else self.finals[0]
        dois = re.findall(r'"doi": "([^"]+)"', payload)
        return f"Done ({dois[0]})." if dois else "Done."


def planned(task_id, specialist, dependencies=(), **extra):
    return {
        "task_id": task_id,
        "description": task_id,
        "assigned_specialist": specialist,
        "expected_output": "output",
        "dependencies": list(dependencies),
        **extra,
    }
