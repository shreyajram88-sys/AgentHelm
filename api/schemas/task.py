"""HTTP payload and result schemas."""

from typing import Any, Literal

from pydantic import BaseModel, Field


class TaskRequest(BaseModel):
    task: str = Field(min_length=1, max_length=20_000)
    execution_mode: Literal["mock", "live"] | None = None
    # Can only add an approval step; the server's own setting cannot be turned off here.
    require_approval: bool = False


class DecisionRequest(BaseModel):
    action: Literal["approve", "edit", "reject"]
    reason: str = ""
    text: str = ""


class TaskResponse(BaseModel):
    task_id: str
    status: str
    execution_mode: Literal["mock", "live"] = "mock"
    final_response: str = ""
    pending_answer: str = ""
    error: str | None = None
    error_category: str | None = None


class TaskDetailResponse(TaskResponse):
    plan: list[dict[str, Any]] = Field(default_factory=list)
    plan_diagnostics: dict[str, list[str]] = Field(default_factory=dict)
    agent_outputs: list[dict[str, Any]] = Field(default_factory=list)
    tool_results: list[dict[str, Any]] = Field(default_factory=list)
    reviewer_feedback: list[dict[str, Any]] = Field(default_factory=list)
    llm_executions: list[dict[str, Any]] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
