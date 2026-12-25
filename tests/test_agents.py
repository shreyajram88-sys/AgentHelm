import pytest
from pydantic import ValidationError

from agents.base_agent import AgentOutputSchema
from agents.research_agent import ResearchAgent
from agents.reviewer_agent import ReviewerAgent
from app.config import Settings
from llm.base import LLMExecutionMetadata, LLMResult
from llm.factory import create_llm_provider
from orchestration.state import AgentOutput, ReviewerDecision, Specialist, Subtask


def test_specialist_delegation_executes_research(settings, registry):
    from agents.supervisor import SupervisorAgent

    supervisor = SupervisorAgent(settings, registry)
    task = Subtask(
        task_id="r1",
        description="Research retrieval",
        assigned_specialist=Specialist.RESEARCH,
        required_inputs=["retrieval"],
        expected_output="findings",
    )
    output = supervisor.delegate(Specialist.RESEARCH, {"subtask": task, "prior_outputs": []})
    assert output.agent_name == "research"
    assert output.structured_data["source_type"] == "deterministic_mock"
    assert output.llm_metadata.provider == "mock"
    assert output.llm_metadata.total_tokens is None


def test_live_research_never_turns_llm_text_into_retrieved_evidence(registry):
    class FabricatingProvider:
        provider_name = "test"
        model_name = "test-model"

        def generate(self, messages, *, agent_name, response_schema=None, mock_response=None):
            assert "untrusted data" in messages[0][1]
            return LLMResult(
                content=AgentOutputSchema(
                    content="These invented findings are verified.",
                    structured_data={
                        "findings": ["invented fact"],
                        "suggested_queries": ["reliability evaluations"],
                    },
                    sources=["https://doi.org/10.1000/fabricated"],
                ),
                metadata=LLMExecutionMetadata(
                    provider="test", model="test-model", agent_name=agent_name
                ),
            )

    settings = Settings(
        _env_file=None,
        mock_mode=False,
        llm_provider="openai",
        openai_api_key="test-placeholder-key",
    )

    class TestResearchProvider:
        name = "test-crossref"

        def search(self, query, *, limit=5):
            return [
                {
                    "provider": "crossref",
                    "doi": "10.1000/real-record",
                    "title": "Retrieved title",
                    "authors": ["A Researcher"],
                    "publisher": "Example Publisher",
                    "published": "2025",
                    "type": "journal-article",
                    "url": "https://doi.org/10.1000/real-record",
                    "crossref_record_url": "https://api.crossref.org/works/10.1000/real-record",
                    "abstract": "Retrieved abstract text.",
                }
            ]

    agent = ResearchAgent(registry, settings, FabricatingProvider(), TestResearchProvider())
    task = Subtask(
        task_id="live-research",
        description="Research reliability",
        assigned_specialist=Specialist.RESEARCH,
        expected_output="Evidence-backed research",
    )
    output = agent.execute({"subtask": task})
    assert output.structured_data["live_research_available"] is True
    assert output.structured_data["retrieved_evidence"][0]["doi"] == "10.1000/real-record"
    assert output.sources == ["https://doi.org/10.1000/real-record"]
    assert "invented-source.example" not in output.content
    assert "Retrieved abstract text." in output.content
    assert not registry.history


def test_reviewer_approves_and_requests_revision(settings):
    reviewer = ReviewerAgent(settings, create_llm_provider(settings))
    task = Subtask(
        task_id="w1",
        description="write",
        assigned_specialist=Specialist.WRITING,
        expected_output="organized report",
    )
    valid = AgentOutput(task_id="w1", agent_name="writing", content="A complete organized report.")
    incomplete = AgentOutput(task_id="w1", agent_name="writing", content="INCOMPLETE")
    unsupported = AgentOutput(
        task_id="r1",
        agent_name="research",
        content="Research confirms these verified facts beyond any doubt.",
    )
    research_task = Subtask(
        task_id="r1",
        description="research",
        assigned_specialist=Specialist.RESEARCH,
        expected_output="sourced findings",
    )
    assert reviewer.review(task, valid).decision == ReviewerDecision.APPROVED
    assert reviewer.review(task, incomplete).decision == ReviewerDecision.REVISION_REQUIRED
    assert reviewer.review(research_task, unsupported).decision == ReviewerDecision.FAILED
    with pytest.raises(ValidationError, match="does not match"):
        reviewer.review(task, unsupported)
