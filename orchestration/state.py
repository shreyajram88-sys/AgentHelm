"""Typed, serializable workflow state and task schemas."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal, TypedDict
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator

from llm.base import LLMExecutionMetadata


class Specialist(StrEnum):
    RESEARCH = "research"
    ANALYSIS = "analysis"
    WRITING = "writing"


class TaskStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class ReviewerDecision(StrEnum):
    APPROVED = "APPROVED"
    REVISION_REQUIRED = "REVISION_REQUIRED"
    FAILED = "FAILED"


class PlannedTask(BaseModel):
    """Task fields the planning model may set; execution state is excluded on purpose.

    Strict provider schemas allow neither length limits nor literal defaults, so length
    limits live on ``Subtask`` and defaults use factories.
    """

    task_id: str = Field(default_factory=lambda: str(uuid4()))
    description: str
    assigned_specialist: Specialist
    required_inputs: list[str] = Field(default_factory=list)
    search_query: str = Field(default_factory=str)
    expected_output: str
    assignment_reason: str = Field(default_factory=str)
    dependencies: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def include_assignment_reason(self) -> "PlannedTask":
        if not self.assignment_reason.strip():
            self.assignment_reason = (
                f"Assigned to {self.assigned_specialist.value} for its specialist capability."
            )
        return self


class Subtask(PlannedTask):
    """A planned task plus the execution state owned by the workflow."""

    description: str = Field(min_length=1)
    expected_output: str = Field(min_length=1)
    status: TaskStatus = TaskStatus.PENDING
    retry_count: int = Field(default=0, ge=0)


class ExecutionPlan(BaseModel):
    subtasks: list[Subtask] = Field(min_length=1)
    missing_information: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_dependencies(self) -> "ExecutionPlan":
        ids = [task.task_id for task in self.subtasks]
        if len(set(ids)) != len(ids):
            raise ValueError("Subtask IDs must be unique")
        known = set(ids)
        for task in self.subtasks:
            if task.task_id in task.dependencies:
                raise ValueError("A task cannot depend on itself")
            missing = set(task.dependencies) - known
            if missing:
                raise ValueError(f"Unknown task dependencies: {sorted(missing)}")
        # Reject cycles with a straightforward depth-first traversal.
        graph = {task.task_id: task.dependencies for task in self.subtasks}
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(task_id: str) -> None:
            if task_id in visiting:
                raise ValueError("Task dependencies must be acyclic")
            if task_id in visited:
                return
            visiting.add(task_id)
            for dependency in graph[task_id]:
                visit(dependency)
            visiting.remove(task_id)
            visited.add(task_id)

        for task_id in ids:
            visit(task_id)
        return self


class ReviewFeedback(BaseModel):
    decision: ReviewerDecision
    feedback: str
    missing_items: list[str] = Field(default_factory=list)
    suggested_search_query: str = ""
    llm_metadata: LLMExecutionMetadata | None = None


class Decision(BaseModel):
    """What a person decided about an answer that was waiting for approval."""

    action: Literal["approve", "edit", "reject"]
    reason: str = Field(default="", max_length=2000)
    text: str = Field(default="", max_length=50_000)
    decided_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def must_be_complete(self) -> "Decision":
        if (self.action == "edit") != bool(self.text.strip()):
            raise ValueError("An edit needs the new text, and only an edit may have one")
        if self.action == "reject" and not self.reason.strip():
            raise ValueError("A rejection needs a reason")
        return self


class AgentOutput(BaseModel):
    task_id: str
    agent_name: str
    content: str
    structured_data: dict[str, Any] = Field(default_factory=dict)
    sources: list[str] = Field(default_factory=list)
    revision: int = Field(default=0, ge=0)
    llm_metadata: LLMExecutionMetadata | None = None


class WorkflowState(TypedDict, total=False):
    task_id: str
    user_request: str
    plan: ExecutionPlan | None
    subtasks: list[Subtask]
    status: str
    current_agent: str
    current_subtask_id: str
    agent_outputs: list[AgentOutput]
    tool_results: list[dict[str, Any]]
    llm_executions: list[LLMExecutionMetadata]
    reviewer_feedback: list[ReviewFeedback]
    retry_count: int
    final_response: str
    pending_answer: str  # Finished, but waiting for approval.
    error: str | None
    error_category: str | None
    metadata: dict[str, Any]
    revision_target: str | None


def new_workflow_state(user_request: str, task_id: str | None = None) -> WorkflowState:
    """Create an initial workflow state, validating user input first."""
    request = user_request.strip()
    if not request:
        raise ValueError("Task request cannot be empty")
    if len(request) > 20_000:
        raise ValueError("Task request exceeds the 20,000 character limit")
    return {
        "task_id": task_id or str(uuid4()),
        "user_request": request,
        "plan": None,
        "subtasks": [],
        "status": "received",
        "current_agent": "supervisor",
        "current_subtask_id": "",
        "agent_outputs": [],
        "tool_results": [],
        "llm_executions": [],
        "reviewer_feedback": [],
        "retry_count": 0,
        "final_response": "",
        "pending_answer": "",
        "error": None,
        "error_category": None,
        "metadata": {},
        "revision_target": None,
    }
