from fastapi.testclient import TestClient

from agents.reviewer_agent import ReviewerAgent
from api.routes.tasks import get_runtime
from app.main import app
from llm.base import LLMExecutionMetadata
from llm.exceptions import LLMErrorCategory, LLMExecutionError
from orchestration.graph import build_workflow
from orchestration.state import ReviewerDecision, ReviewFeedback


def test_workflow_reaches_final_response(runtime):
    result = runtime.run(
        "Research three approaches to improving LLM application reliability, compare their "
        "advantages and disadvantages, and prepare a technical summary."
    )
    assert result["status"] == "completed"
    assert "Technical Summary" in result["final_response"]
    assert len(result["subtasks"]) == 5
    assert all(task.status.value == "completed" for task in result["subtasks"])
    assert result["metadata"]["plan_validated"] is True
    assert len(result["tool_results"]) == 3
    assert all(item["tool_name"] == "research_mock" for item in result["tool_results"])
    assert all(item["success"] is True for item in result["tool_results"])
    assert len(result["llm_executions"]) == 12
    assert all(item.provider == "mock" for item in result["llm_executions"])
    assert all(item.total_tokens is None for item in result["llm_executions"])


def test_workflow_rejects_empty_request(runtime):
    import pytest

    with pytest.raises(ValueError, match="cannot be empty"):
        runtime.run("  ")


def test_api_health_and_task_endpoints(runtime):
    app.dependency_overrides[get_runtime] = lambda: runtime
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    created = client.post("/tasks", json={"task": "Research reliability approaches"})
    assert created.status_code == 200
    task_id = created.json()["task_id"]
    task_details = client.get(f"/tasks/{task_id}")
    assert task_details.status_code == 200
    assert len(task_details.json()["tool_results"]) == 3
    assert len(task_details.json()["llm_executions"]) == 12
    assert set(task_details.json()["plan_diagnostics"]) == {
        "missing_information",
        "assumptions",
    }
    assert (
        client.post("/tasks", json={"task": "Prepare a note", "execution_mode": "live"}).status_code
        == 409
    )
    assert client.get("/tasks/unknown").status_code == 404
    assert client.post("/tasks", json={"task": ""}).status_code == 422
    app.dependency_overrides.clear()


def test_api_reports_workflow_failure(settings, registry):
    class BrokenResearchTool:
        def run(self, raw_input, agent_name):
            raise RuntimeError("simulated tool failure")

    registry._tools["research_mock"] = BrokenResearchTool()
    app.dependency_overrides[get_runtime] = lambda: build_workflow(settings, registry)
    response = TestClient(app).post("/tasks", json={"task": "Research reliability approaches"})
    app.dependency_overrides.clear()
    assert response.status_code == 500
    assert "Specialist execution failed" in response.json()["detail"]["message"]


def test_workflow_handles_agent_failure(settings, registry):
    class BrokenResearchTool:
        def run(self, raw_input, agent_name):
            raise RuntimeError("simulated tool failure")

    registry._tools["research_mock"] = BrokenResearchTool()
    failing_runtime = build_workflow(settings, registry)
    result = failing_runtime.run("Research reliability approaches")
    assert result["status"] == "failed"
    assert "Specialist execution failed" in result["error"]


def test_workflow_routes_revision_and_feedback(settings, registry, monkeypatch):
    original_review = ReviewerAgent.review
    review_count = 0

    def revise_once(self, subtask, output, original_request="", evidence=None):
        nonlocal review_count
        review_count += 1
        if review_count == 1:
            return ReviewFeedback(
                decision=ReviewerDecision.REVISION_REQUIRED,
                feedback="Add a clear limitations section.",
            )
        return original_review(self, subtask, output, original_request, evidence)

    monkeypatch.setattr(ReviewerAgent, "review", revise_once)
    result = build_workflow(settings, registry).run("Prepare a short technical note")
    assert result["status"] == "completed"
    assert result["retry_count"] == 1
    assert result["agent_outputs"][-1].revision == 1
    assert "Addressed: Add a clear limitations section." in result["final_response"]


def test_workflow_stops_after_retry_limit(settings, registry, monkeypatch):
    settings.max_retries = 1

    def always_revise(self, subtask, output, original_request="", evidence=None):
        return ReviewFeedback(
            decision=ReviewerDecision.REVISION_REQUIRED,
            feedback="Keep revising.",
        )

    monkeypatch.setattr(ReviewerAgent, "review", always_revise)
    result = build_workflow(settings, registry).run("Prepare a short technical note")
    assert result["status"] == "failed"
    assert result["retry_count"] == 1
    assert result["error"] == "Reviewer retries exhausted"


def test_provider_failure_is_safe_and_metadata_is_retained(registry):
    from app.config import Settings

    class FailingProvider:
        provider_name = "groq"
        model_name = "owner-selected-model"

        def generate(self, messages, *, agent_name, response_schema=None, mock_response=None):
            metadata = LLMExecutionMetadata(
                provider="groq",
                model="owner-selected-model",
                agent_name=agent_name,
                status="error",
                error_category="authentication",
            )
            raise LLMExecutionError(
                LLMErrorCategory.AUTHENTICATION,
                metadata=metadata,
            )

    settings = Settings(
        _env_file=None,
        mock_mode=False,
        llm_provider="groq",
        groq_api_key="test-placeholder-key",
        groq_model="owner-selected-model",
    )
    runtime = build_workflow(settings, registry, llm_provider=FailingProvider())
    result = runtime.run("Prepare a short note")
    assert result["status"] == "failed"
    assert result["error_category"] == "authentication"
    assert "credentials" in result["error"]
    assert result["llm_executions"][0].status == "error"
    assert "test-placeholder-key" not in result["error"]

    app.dependency_overrides[get_runtime] = lambda: runtime
    client = TestClient(app)
    response = client.post("/tasks", json={"task": "Prepare a short note"})
    assert response.status_code == 502
    assert "test-placeholder-key" not in response.text
    task_id = response.json()["detail"]["task_id"]
    details = client.get(f"/tasks/{task_id}")
    app.dependency_overrides.clear()
    assert details.status_code == 200
    assert details.json()["error_category"] == "authentication"
    assert details.json()["llm_executions"][0]["status"] == "error"
