"""Deterministic illustrative findings, clearly marked as synthetic."""

from typing import Any

from pydantic import BaseModel, Field

from tools.base import BaseTool


class ResearchMockInput(BaseModel):
    topic: str = Field(min_length=1, max_length=500)


class ResearchMockOutput(BaseModel):
    topic: str
    findings: list[str]
    source_type: str = "deterministic_mock"
    disclaimer: str = "Illustrative mock output; not live web research or verified evidence."


class ResearchMockTool(BaseTool[ResearchMockInput, ResearchMockOutput]):
    name = "research_mock"
    description = "Return clearly labeled synthetic research examples for offline demos."
    input_schema = ResearchMockInput
    output_schema = ResearchMockOutput
    authorized_agents = frozenset({"research"})

    def execute(self, data: ResearchMockInput) -> dict[str, Any]:
        topic = data.topic.lower()
        library = {
            "retrieval": [
                "Retrieval augmentation can ground answers in a supplied knowledge corpus.",
                "Quality depends on document coverage, chunking, and retrieval relevance.",
            ],
            "evaluation": [
                "Automated evaluations can repeatedly check known task criteria.",
                "A benchmark can miss real user behavior and needs maintained examples.",
            ],
            "guardrails": [
                "Input and output validation can reject malformed or disallowed results.",
                "Rules can add latency and may not cover ambiguous or novel cases.",
            ],
        }
        key = next((k for k in library if k in topic), None)
        findings = library.get(
            key,
            [
                f"This mock result represents the topic '{data.topic}'.",
                "A real research pass should verify claims against cited sources.",
            ],
        )
        return {"topic": data.topic, "findings": findings}
