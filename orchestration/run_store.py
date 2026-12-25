"""Keeps each run on disk after every step, so an interrupted run can continue later."""

import logging
import os
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from llm.base import LLMExecutionMetadata
from orchestration.state import AgentOutput, ExecutionPlan, ReviewFeedback, Subtask, WorkflowState

logger = logging.getLogger(__name__)


class SavedRun(BaseModel):
    """File form of ``WorkflowState``."""

    task_id: str
    user_request: str
    plan: ExecutionPlan | None = None
    subtasks: list[Subtask] = Field(default_factory=list)
    status: str
    current_agent: str = "supervisor"
    current_subtask_id: str = ""
    agent_outputs: list[AgentOutput] = Field(default_factory=list)
    tool_results: list[dict[str, Any]] = Field(default_factory=list)
    llm_executions: list[LLMExecutionMetadata] = Field(default_factory=list)
    reviewer_feedback: list[ReviewFeedback] = Field(default_factory=list)
    retry_count: int = 0
    final_response: str = ""
    pending_answer: str = ""
    error: str | None = None
    error_category: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    revision_target: str | None = None


class RunStore:
    def __init__(self, directory: str) -> None:
        self.directory = Path(directory)

    def _path(self, task_id: str) -> Path | None:
        # IDs also arrive from the API, so they must not be able to name other files.
        is_safe = re.fullmatch(r"[A-Za-z0-9_-]{1,64}", task_id)
        return self.directory / f"{task_id}.json" if is_safe else None

    def recording_path(self, task_id: str) -> Path | None:
        path = self._path(task_id)
        return path and path.with_suffix(".recording.jsonl")

    def trace_path(self, task_id: str) -> Path | None:
        path = self._path(task_id)
        return path and path.with_suffix(".trace.jsonl")

    def save(self, state: WorkflowState) -> None:
        """Save a snapshot; a run must not fail because its copy could not be written."""
        path = self._path(state["task_id"])
        if path is None:
            return
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            partial = path.with_suffix(".tmp")
            partial.write_text(SavedRun(**state).model_dump_json(indent=1), encoding="utf-8")
            os.replace(partial, path)  # Never leaves a half-written run behind.
        except (OSError, ValueError) as exc:
            logger.warning(
                "Run could not be saved; it cannot be resumed after a restart",
                extra={"task_id": state["task_id"], "error_type": type(exc).__name__},
            )

    def load(self, task_id: str) -> WorkflowState | None:
        path = self._path(task_id)
        try:
            if path is None or not path.is_file():
                return None
            saved = SavedRun.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning(
                "Saved run could not be read",
                extra={"task_id": task_id, "error_type": type(exc).__name__},
            )
            return None
        return {name: getattr(saved, name) for name in SavedRun.model_fields}  # type: ignore
