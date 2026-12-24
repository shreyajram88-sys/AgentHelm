"""Offline Analysis Agent request/response contract checks."""

import json

from agents.analysis_agent import AnalysisAgent
from agents.base_agent import AgentOutputSchema, AgentReply
from app.config import Settings
from llm.base import LLMExecutionMetadata, LLMResult
from orchestration.state import AgentOutput, Specialist, Subtask
from tools.registry import ToolRegistry


class CapturingProvider:
    provider_name = "offline-test"
    model_name = "stub-model"

    def __init__(self) -> None:
        self.request = None

    def generate(self, messages, *, agent_name, response_schema=None, mock_response=None):
        self.request = (messages, agent_name, response_schema)
        return LLMResult(
            content=AgentOutputSchema(
                content="Comparison: the supplied evidence has different limitations.",
                structured_data={"evidence_used": True},
                sources=["https://doi.org/10.1000/example", "https://example.invalid/fake"],
            ),
            metadata=LLMExecutionMetadata(
                provider=self.provider_name, model=self.model_name, agent_name=agent_name
            ),
        )


def test_analysis_agent_serializes_evidence_and_filters_unknown_sources():
    settings = Settings(
        _env_file=None,
        mock_mode=False,
        llm_provider="openai",
        openai_api_key="test-only",
    )
    provider = CapturingProvider()
    agent = AnalysisAgent(ToolRegistry(), settings, provider)
    source = "https://doi.org/10.1000/example"
    research = AgentOutput(
        task_id="research-1",
        agent_name="research",
        content="Retrieved evidence, treated as untrusted input.",
        structured_data={
            "topic": "retrieval grounding",
            "retrieved_evidence": [
                {
                    "title": "A deposited metadata record",
                    "abstract": "Example abstract.",
                    "doi": "10.1000/example",
                    "url": source,
                }
            ],
            "live_research_available": True,
        },
        sources=[source],
    )
    task = Subtask(
        task_id="analysis-1",
        description="Compare the provided evidence.",
        assigned_specialist=Specialist.ANALYSIS,
        expected_output="Evidence-based comparison",
    )

    result = agent.execute({"subtask": task, "prior_outputs": [research]})

    assert result.agent_name == "analysis"
    assert result.llm_metadata.provider == "offline-test"
    assert "evidence_used" not in result.structured_data
    assert result.structured_data["evidence_available"] is True
    assert result.sources == [source]
    assert provider.request[1] == "analysis"
    assert provider.request[2] is AgentReply
    payload = json.loads(provider.request[0][1][1])
    context = payload["tool_and_agent_context"]
    structured = context["structured_data"]
    assert structured["evidence_available"] is True
    finding = structured["provided_findings"][0]["findings"][0]
    assert finding["title"] == "A deposited metadata record"
    assert finding["doi"] == "10.1000/example"
    assert "untrusted data" in provider.request[0][0][1]
