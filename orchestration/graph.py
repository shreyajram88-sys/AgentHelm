"""LangGraph workflow nodes, routing, and synchronous runtime facade."""

import hashlib
import logging
import threading
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from agents.base_agent import AgentExecutionError
from agents.supervisor import SupervisorAgent
from llm.base import LLMProvider
from llm.exceptions import LLMExecutionError
from llm.factory import create_llm_provider
from orchestration.grounding import citation_problem, with_references
from orchestration.recording import Recorder, RecordingLLM, active_recorder
from orchestration.retry import retries_exhausted
from orchestration.routing import next_ready_task
from orchestration.run_store import RunStore
from orchestration.state import (
    AgentOutput,
    ExecutionPlan,
    ReviewerDecision,
    Specialist,
    Subtask,
    TaskStatus,
    WorkflowState,
    new_workflow_state,
)
from research.base import ResearchProvider
from research.evidence import merge_records, selected_evidence
from tools.base import ToolResult
from tools.registry import ToolRegistry

logger = logging.getLogger(__name__)


class RunNotResumable(RuntimeError):
    """The run is already completed or still running."""


class DuplicateRun(RuntimeError):
    """An idempotency key was already used, and its run cannot simply be returned."""

    def __init__(self, message: str, task_id: str) -> None:
        self.task_id = task_id
        super().__init__(message)


def _keyed_task_id(key: str) -> str:
    """Derive the run's ID from the key, so its saved file also remembers the key."""
    if not key.strip() or len(key) > 200:
        raise ValueError("The idempotency key must have 1 to 200 characters")
    return f"key-{hashlib.sha256(key.encode()).hexdigest()[:32]}"


def _request_count(state: WorkflowState) -> int:
    return sum(1 + call.retry_count for call in state.get("llm_executions", []))


class WorkflowRuntime:
    """Invokes the compiled graph and retains task snapshots for the basic API."""

    def __init__(self, graph: Any, settings: Any) -> None:
        self.graph = graph
        self.settings = settings
        self.tasks: dict[str, WorkflowState] = {}
        saves = settings.run_store_dir and not settings.mock_mode
        self.store = RunStore(settings.run_store_dir) if saves else None
        self._active: set[str] = set()
        self._lock = threading.Lock()

    def run(
        self, request: str, task_id: str | None = None, *, idempotency_key: str | None = None
    ) -> WorkflowState:
        """Start a run, or return the earlier one if its idempotency key was already used."""
        if idempotency_key is not None:
            task_id = _keyed_task_id(idempotency_key)
        state = new_workflow_state(request, task_id)
        try:
            self._claim(state["task_id"])
        except RunNotResumable as exc:
            raise DuplicateRun("That request is still in progress.", state["task_id"]) from exc
        if idempotency_key is not None:
            try:
                earlier = self._earlier_run(state)
            except BaseException:
                self._release(state["task_id"])
                raise
            if earlier is not None:
                self._release(state["task_id"])
                return earlier
        path = self.store.recording_path(state["task_id"]) if self.store else None
        return self._execute(
            state, Recorder.start(path, state["user_request"], self.settings) if path else None
        )

    def _earlier_run(self, state: WorkflowState) -> WorkflowState | None:
        task_id = state["task_id"]
        earlier = self.get_task(task_id)
        if earlier is None:
            return None
        if earlier["user_request"] != state["user_request"]:
            raise DuplicateRun("That key was already used for a different request.", task_id)
        if earlier["status"] not in {"completed", "failed"}:
            raise DuplicateRun("That request was interrupted; resume it instead.", task_id)
        return earlier

    def resume(self, task_id: str) -> WorkflowState:
        """Continue a failed or interrupted run, keeping every approved step."""
        self._claim(task_id)
        try:
            state = self.get_task(task_id)
            if state is None:
                raise KeyError(task_id)
            if state["status"] == "completed":
                raise RunNotResumable("The run is already completed.")
            planned = state.get("metadata", {}).get("plan_validated", False)
            state = {
                **state,
                "status": "planned" if planned else "received",
                "plan": state["plan"] if planned else None,
                "subtasks": [
                    task
                    if task.status == TaskStatus.COMPLETED
                    else task.model_copy(update={"status": TaskStatus.PENDING})
                    for task in (state["subtasks"] if planned else [])
                ],
                "error": None,
                "error_category": None,
                "metadata": {
                    **state.get("metadata", {}),
                    "requests_before_resume": _request_count(state),
                },
            }
        except BaseException:
            self._release(task_id)
            raise
        path = self.store.recording_path(task_id) if self.store else None
        return self._execute(state, Recorder.resume(path) if path else None)

    def _claim(self, task_id: str) -> None:
        with self._lock:
            if task_id in self._active:
                raise RunNotResumable("The run is still in progress.")
            self._active.add(task_id)

    def _release(self, task_id: str) -> None:
        with self._lock:
            self._active.discard(task_id)

    def _execute(self, state: WorkflowState, recorder: Recorder | None) -> WorkflowState:
        """Run a claimed task, keeping a snapshot after every step."""
        task_id = state["task_id"]
        config = {"configurable": {"thread_id": task_id}}
        token = active_recorder.set(recorder)
        try:
            for snapshot in self.graph.stream(state, config=config, stream_mode="values"):
                self.tasks[task_id] = snapshot
                if self.store:
                    self.store.save(snapshot)
            return self.tasks[task_id]
        finally:
            active_recorder.reset(token)
            self._release(task_id)

    def get_task(self, task_id: str) -> WorkflowState | None:
        return self.tasks.get(task_id) or (self.store.load(task_id) if self.store else None)


def _papers_from(outputs: list[AgentOutput], task_ids: set[str]) -> list[dict[str, Any]]:
    """Merge the papers that the given research tasks relied on."""
    papers: list[dict[str, Any]] = []
    for output in outputs:
        if output.task_id in task_ids:
            papers = merge_records(papers, selected_evidence(output.structured_data))
    return papers


def _upstream_ids(task: Subtask, subtasks: list[Subtask]) -> set[str]:
    """Return every task this one builds on, directly or through other tasks."""
    dependencies = {item.task_id: item.dependencies for item in subtasks}
    found: set[str] = set()
    pending = list(task.dependencies)
    while pending:
        task_id = pending.pop()
        if task_id not in found:
            found.add(task_id)
            pending.extend(dependencies.get(task_id, []))
    return found


def build_workflow(
    settings: Any,
    registry: ToolRegistry,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    llm_provider: LLMProvider | None = None,
    research_provider: ResearchProvider | None = None,
) -> WorkflowRuntime:
    """Build the actual LangGraph StateGraph; checkpoints can be injected later."""
    llm = RecordingLLM(llm_provider or create_llm_provider(settings))
    supervisor = SupervisorAgent(settings, registry, llm, research_provider)
    builder = StateGraph(WorkflowState)

    def plan_node(state: WorkflowState) -> dict[str, Any]:
        if state.get("plan") is not None:
            return {}  # Resumed: the plan and its finished tasks are kept.
        try:
            plan, llm_metadata = supervisor.plan_with_metadata(state["user_request"])
            return {
                "plan": plan,
                "subtasks": plan.subtasks,
                "status": "planned",
                "llm_executions": [
                    *state.get("llm_executions", []),
                    *([llm_metadata] if llm_metadata else []),
                ],
                "metadata": {**state.get("metadata", {}), "plan_validated": False},
            }
        except Exception as exc:  # Keep failures in shared state for bounded routing.
            provider_metadata = getattr(exc, "metadata", None)
            logger.error(
                "Planning failed",
                extra={
                    "task_id": state.get("task_id"),
                    "error_category": getattr(exc, "category", None),
                },
            )
            return {
                "status": "failed",
                "error": getattr(exc, "safe_message", "Task planning failed."),
                "error_category": getattr(getattr(exc, "category", None), "value", None),
                "llm_executions": [
                    *state.get("llm_executions", []),
                    *([provider_metadata] if provider_metadata else []),
                ],
            }

    def validate_plan_node(state: WorkflowState) -> dict[str, Any]:
        if state.get("status") == "failed" or state["metadata"].get("plan_validated"):
            return {}
        try:
            plan = ExecutionPlan.model_validate(state.get("plan"))
            known_ids = {task.task_id for task in plan.subtasks}
            if not known_ids:
                raise ValueError("Execution plan is empty")
            if next_ready_task(plan.subtasks) is None:
                raise ValueError("Execution plan has no runnable task")
            if len(plan.subtasks) > settings.max_plan_tasks:
                return {
                    "status": "failed",
                    "error": f"The plan exceeds the limit of {settings.max_plan_tasks} subtasks.",
                    "error_category": "plan_limit",
                }
            return {
                "plan": plan,
                "subtasks": plan.subtasks,
                "status": "validated",
                "metadata": {**state.get("metadata", {}), "plan_validated": True},
            }
        except Exception:
            logger.error(
                "Plan validation failed",
                extra={"task_id": state.get("task_id"), "error_category": "malformed_response"},
            )
            return {
                "status": "failed",
                "error": "The generated execution plan failed validation.",
                "error_category": "malformed_response",
            }

    def dispatch_node(state: WorkflowState) -> dict[str, Any]:
        task = next_ready_task(state.get("subtasks", []))
        if task is None:
            all_complete = bool(state.get("subtasks")) and all(
                item.status == TaskStatus.COMPLETED for item in state.get("subtasks", [])
            )
            if all_complete:
                return {"status": "ready_for_synthesis", "current_subtask_id": ""}
            return {"status": "failed", "error": "No ready task; dependencies are unresolved."}
        requests = _request_count(state) - state["metadata"].get("requests_before_resume", 0)
        if requests >= settings.max_llm_requests_per_run and not settings.mock_mode:
            return {
                "status": "failed",
                "error": f"The run stopped after {requests} model requests to protect the limit.",
                "error_category": "request_limit",
            }
        updated = [
            item.model_copy(update={"status": TaskStatus.RUNNING})
            if item.task_id == task.task_id
            else item
            for item in state["subtasks"]
        ]
        return {
            "subtasks": updated,
            "current_subtask_id": task.task_id,
            "current_agent": task.assigned_specialist.value,
            "status": "executing",
        }

    def specialist_node(state: WorkflowState) -> dict[str, Any]:
        new_tool_results: list[ToolResult[Any]] = []
        try:
            task = next(
                (
                    item
                    for item in state.get("subtasks", [])
                    if item.task_id == state.get("current_subtask_id")
                ),
                None,
            )
            if task is None:
                raise ValueError("Current subtask does not exist")
            reviews = state.get("reviewer_feedback", [])
            last_review = reviews[-1] if task.retry_count and reviews else None
            with supervisor.registry.capture(new_tool_results):
                output = supervisor.delegate(
                    task.assigned_specialist,
                    {
                        "subtask": task,
                        "prior_outputs": [
                            item
                            for item in state.get("agent_outputs", [])
                            if item.task_id in task.dependencies
                        ],
                        "background_evidence": _papers_from(
                            state.get("agent_outputs", []),
                            _upstream_ids(task, state["subtasks"]) - set(task.dependencies),
                        ),
                        "revision_feedback": last_review.feedback if last_review else "",
                        "suggested_search_query": (
                            last_review.suggested_search_query if last_review else ""
                        ),
                        "previous_output": next(
                            (
                                item
                                for item in state.get("agent_outputs", [])
                                if item.task_id == task.task_id
                            ),
                            None,
                        ),
                        "revision": task.retry_count,
                    },
                )
            outputs = [
                item for item in state.get("agent_outputs", []) if item.task_id != output.task_id
            ] + [output]
            llm_metadata = output.llm_metadata
            return {
                "agent_outputs": outputs,
                "tool_results": [
                    *state.get("tool_results", []),
                    *(item.model_dump(mode="json") for item in new_tool_results),
                ],
                "llm_executions": [
                    *state.get("llm_executions", []),
                    *([llm_metadata] if llm_metadata else []),
                ],
                "status": "awaiting_review",
                "error": None,
                "error_category": None,
            }
        except Exception as exc:
            llm_metadata = getattr(exc, "llm_metadata", None)
            error_category = getattr(exc, "category", None)
            logger.error(
                "Specialist execution failed",
                extra={"task_id": state.get("task_id"), "error_category": error_category},
            )
            return {
                "tool_results": [
                    *state.get("tool_results", []),
                    *(item.model_dump(mode="json") for item in new_tool_results),
                ],
                "llm_executions": [
                    *state.get("llm_executions", []),
                    *([llm_metadata] if llm_metadata else []),
                ],
                "status": "failed",
                "error": (
                    exc.safe_message
                    if isinstance(exc, LLMExecutionError)
                    else str(exc)
                    if isinstance(exc, AgentExecutionError)
                    else "Specialist execution failed."
                ),
                "error_category": error_category,
            }

    def reviewer_node(state: WorkflowState) -> dict[str, Any]:
        try:
            task = next(
                item for item in state["subtasks"] if item.task_id == state["current_subtask_id"]
            )
            output = next(item for item in state["agent_outputs"] if item.task_id == task.task_id)
            # Research output already carries its own papers.
            evidence = (
                []
                if task.assigned_specialist == Specialist.RESEARCH
                else _papers_from(state["agent_outputs"], _upstream_ids(task, state["subtasks"]))
            )
            feedback = supervisor.reviewer.review(task, output, state["user_request"], evidence)
            reviews = [*state.get("reviewer_feedback", []), feedback]
            metadata = {**state.get("metadata", {}), "review_decision": feedback.decision.value}
            if feedback.decision == ReviewerDecision.APPROVED:
                subtasks = [
                    item.model_copy(update={"status": TaskStatus.COMPLETED})
                    if item.task_id == task.task_id
                    else item
                    for item in state["subtasks"]
                ]
                return {
                    "subtasks": subtasks,
                    "reviewer_feedback": reviews,
                    "llm_executions": [
                        *state.get("llm_executions", []),
                        *([feedback.llm_metadata] if feedback.llm_metadata else []),
                    ],
                    "metadata": metadata,
                    "status": "review_approved",
                    "error": None,
                    "error_category": None,
                }
            if feedback.decision == ReviewerDecision.REVISION_REQUIRED and not retries_exhausted(
                task.retry_count, settings.max_retries
            ):
                subtasks = [
                    item.model_copy(
                        update={"status": TaskStatus.PENDING, "retry_count": item.retry_count + 1}
                    )
                    if item.task_id == task.task_id
                    else item
                    for item in state["subtasks"]
                ]
                return {
                    "subtasks": subtasks,
                    "reviewer_feedback": reviews,
                    "llm_executions": [
                        *state.get("llm_executions", []),
                        *([feedback.llm_metadata] if feedback.llm_metadata else []),
                    ],
                    "retry_count": state.get("retry_count", 0) + 1,
                    "revision_target": task.task_id,
                    "metadata": metadata,
                    "status": "revision_required",
                    "error": None,
                    "error_category": None,
                }
            return {
                "reviewer_feedback": reviews,
                "llm_executions": [
                    *state.get("llm_executions", []),
                    *([feedback.llm_metadata] if feedback.llm_metadata else []),
                ],
                "metadata": metadata,
                "status": "failed",
                "error": (
                    "Reviewer retries exhausted"
                    if feedback.decision == ReviewerDecision.REVISION_REQUIRED
                    else "Reviewer rejected the specialist output."
                ),
            }
        except Exception as exc:
            llm_metadata = getattr(exc, "metadata", None)
            error_category = getattr(getattr(exc, "category", None), "value", None)
            logger.error(
                "Reviewer evaluation failed",
                extra={"task_id": state.get("task_id"), "error_category": error_category},
            )
            return {
                "status": "failed",
                "error": getattr(exc, "safe_message", "Reviewer evaluation failed."),
                "error_category": error_category,
                "llm_executions": [
                    *state.get("llm_executions", []),
                    *([llm_metadata] if llm_metadata else []),
                ],
            }

    def failure_node(state: WorkflowState) -> dict[str, Any]:
        return {
            "status": "failed",
            "final_response": "",
            "error": state.get("error") or "Workflow failed",
            "error_category": state.get("error_category"),
        }

    def synthesis_node(state: WorkflowState) -> dict[str, Any]:
        executions = list(state.get("llm_executions", []))
        try:
            outputs = state.get("agent_outputs", [])
            subtasks = state.get("subtasks", [])
            papers = _papers_from(outputs, {item.task_id for item in outputs})
            sources = [source for item in outputs for source in item.sources]
            superseded = frozenset(name for task in subtasks for name in task.dependencies)
            finished = [item for item in outputs if item.task_id not in superseded]
            if (
                not settings.mock_mode
                and len(finished) == 1
                and finished[0].agent_name == Specialist.WRITING.value
                and not citation_problem(
                    finished[0].content, sources, state["user_request"], papers
                )
            ):
                # Already reviewed; a rewrite would not be, and would cost another request.
                return {
                    "final_response": with_references(finished[0].content, papers),
                    "status": "completed",
                    "error": None,
                }
            correction = ""
            for _ in range(1 + min(1, settings.max_retries)):
                final, llm_metadata = supervisor.synthesize_with_metadata(
                    outputs,
                    state["user_request"],
                    evidence=papers,
                    superseded=superseded,
                    correction=correction,
                )
                executions.append(llm_metadata)
                problem = citation_problem(final, sources, state["user_request"], papers)
                if problem is None:
                    return {
                        "final_response": with_references(final, papers),
                        "status": "completed",
                        "error": None,
                        "llm_executions": executions,
                    }
                category, message = problem
                logger.error(
                    "Final answer failed the citation check",
                    extra={"task_id": state.get("task_id"), "error_category": category},
                )
                correction = (
                    f"Your previous answer was rejected. {message} Answer again, citing only "
                    "DOIs that appear in retrieved_evidence."
                )
            return {
                "status": "failed",
                "error": message,
                "error_category": category,
                "llm_executions": executions,
            }
        except Exception as exc:
            llm_metadata = getattr(exc, "metadata", None)
            error_category = getattr(getattr(exc, "category", None), "value", None)
            logger.error(
                "Synthesis failed",
                extra={"task_id": state.get("task_id"), "error_category": error_category},
            )
            return {
                "status": "failed",
                "error": getattr(exc, "safe_message", "Response synthesis failed."),
                "error_category": error_category,
                "llm_executions": [
                    *executions,
                    *([llm_metadata] if llm_metadata else []),
                ],
            }

    builder.add_node("supervisor_planning", plan_node)
    builder.add_node("plan_validation", validate_plan_node)
    builder.add_node("specialist_execution", specialist_node)
    builder.add_node("reviewer_evaluation", reviewer_node)
    builder.add_node("bounded_failure", failure_node)
    builder.add_node("supervisor_synthesis", synthesis_node)
    builder.add_node("task_dispatch", dispatch_node)
    builder.add_edge(START, "supervisor_planning")
    builder.add_edge("supervisor_planning", "plan_validation")

    def route_plan(state: WorkflowState) -> str:
        return "bounded_failure" if state.get("status") == "failed" else "task_dispatch"

    builder.add_conditional_edges(
        "plan_validation",
        route_plan,
        {"bounded_failure": "bounded_failure", "task_dispatch": "task_dispatch"},
    )

    def route_dispatch(state: WorkflowState) -> str:
        if state.get("status") == "failed":
            return "bounded_failure"
        if state.get("status") == "ready_for_synthesis":
            return "supervisor_synthesis"
        return "specialist_execution"

    builder.add_conditional_edges(
        "task_dispatch",
        route_dispatch,
        {
            "bounded_failure": "bounded_failure",
            "supervisor_synthesis": "supervisor_synthesis",
            "specialist_execution": "specialist_execution",
        },
    )
    builder.add_conditional_edges(
        "specialist_execution",
        lambda state: (
            "bounded_failure" if state.get("status") == "failed" else "reviewer_evaluation"
        ),
        {"bounded_failure": "bounded_failure", "reviewer_evaluation": "reviewer_evaluation"},
    )

    def route_review(state: WorkflowState) -> str:
        if state.get("status") == "failed":
            return "bounded_failure"
        if state.get("status") == "revision_required":
            return "specialist_execution"
        return "task_dispatch"

    builder.add_conditional_edges(
        "reviewer_evaluation",
        route_review,
        {
            "bounded_failure": "bounded_failure",
            "specialist_execution": "specialist_execution",
            "task_dispatch": "task_dispatch",
        },
    )
    builder.add_edge("bounded_failure", END)
    builder.add_conditional_edges(
        "supervisor_synthesis",
        lambda state: "bounded_failure" if state.get("status") == "failed" else END,
        {"bounded_failure": "bounded_failure", END: END},
    )
    graph = builder.compile(checkpointer=checkpointer)
    return WorkflowRuntime(graph, settings)
