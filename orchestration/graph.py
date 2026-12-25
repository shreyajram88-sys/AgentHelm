"""LangGraph workflow nodes, routing, and synchronous runtime facade."""

import hashlib
import logging
import math
import threading
from collections.abc import Callable
from time import monotonic
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from agents.base_agent import AgentExecutionError
from agents.supervisor import SupervisorAgent
from llm.base import LLMProvider
from llm.exceptions import LLMExecutionError
from llm.factory import create_llm_provider
from llm.run_control import RunControl, RunStopped, active_control
from orchestration.grounding import citation_problem, with_references
from orchestration.recording import (
    Recorder,
    RecordingLLM,
    active_recorder,
    answer_fingerprint,
)
from orchestration.retry import retries_exhausted
from orchestration.routing import next_ready_task
from orchestration.run_store import RunStore
from orchestration.state import (
    AgentOutput,
    Decision,
    ExecutionPlan,
    ReviewerDecision,
    Specialist,
    Subtask,
    TaskStatus,
    WorkflowState,
    new_workflow_state,
)
from orchestration.tracing import active_trace_file, mark_error, set_known, traced, traced_step
from research.base import ResearchProvider
from research.evidence import merge_records, selected_evidence
from tools.base import ToolResult
from tools.registry import ToolRegistry

logger = logging.getLogger(__name__)


# A run in any other state was interrupted while working.
FINAL_STATUSES = {"completed", "rejected", "awaiting_approval"}
STOPPED_STATUSES = {"failed", "stopped_budget", "cancelled"}


class RunNotResumable(RuntimeError):
    """The run is still running, or needs no further work."""


class NotAwaitingApproval(RuntimeError):
    """The run has no answer waiting for a decision."""


class RunsLimited(RuntimeError):
    """Too many live runs were started in the last hour."""

    def __init__(self, limit: int, retry_after: int) -> None:
        self.retry_after = retry_after
        super().__init__(f"Only {limit} live runs may start per hour; try again later.")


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


class WorkflowRuntime:
    """Invokes the compiled graph and retains task snapshots for the basic API."""

    def __init__(self, graph: Any, settings: Any) -> None:
        self.graph = graph
        self.settings = settings
        self.tasks: dict[str, WorkflowState] = {}
        saves = settings.run_store_dir and not settings.mock_mode
        self.store = RunStore(settings.run_store_dir) if saves else None
        self._active: dict[str, RunControl] = {}
        self._lock = threading.Lock()
        self._starts: list[float] = []  # When live runs started or resumed, in this process.
        self.before_publishing: Callable[[], None] = lambda: None  # Lets a replay stop here.
        self.step_seconds = 0.0  # Pause between steps, so people can follow a scripted run.

    def run(
        self,
        request: str,
        task_id: str | None = None,
        *,
        idempotency_key: str | None = None,
        require_approval: bool = False,
    ) -> WorkflowState:
        """Start a run, or return the earlier one if its idempotency key was already used."""
        if idempotency_key is not None:
            task_id = _keyed_task_id(idempotency_key)
        state = new_workflow_state(request, task_id)
        require_approval = require_approval or self.settings.require_approval
        if require_approval:
            state["metadata"] = {"approval_required": True}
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
        try:
            self._count_start()
        except RunsLimited:
            self._release(state["task_id"])
            raise
        path = self.store.recording_path(state["task_id"]) if self.store else None
        recorder = path and Recorder.start(
            path, state["user_request"], self.settings, require_approval=require_approval
        )
        return self._execute(state, recorder)

    def _earlier_run(self, state: WorkflowState) -> WorkflowState | None:
        task_id = state["task_id"]
        earlier = self.get_task(task_id)
        if earlier is None:
            return None
        if earlier["user_request"] != state["user_request"]:
            raise DuplicateRun("That key was already used for a different request.", task_id)
        if earlier["status"] not in FINAL_STATUSES | STOPPED_STATUSES:
            raise DuplicateRun("That request was interrupted; resume it instead.", task_id)
        return earlier

    def resume(self, task_id: str) -> WorkflowState:
        """Continue a failed, stopped or interrupted run, keeping every approved step."""
        self._claim(task_id)
        try:
            state = self.get_task(task_id)
            if state is None:
                raise KeyError(task_id)
            if state["status"] in FINAL_STATUSES:
                status = state["status"].replace("_", " ")
                raise RunNotResumable(f"The run is already {status}.")
            self._count_start()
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
            }
        except BaseException:
            self._release(task_id)
            raise
        path = self.store.recording_path(task_id) if self.store else None
        return self._execute(state, Recorder.resume(path) if path else None, resumed=True)

    def decide(self, task_id: str, decision: Decision) -> WorkflowState:
        """Publish, edit or reject an answer that is waiting for approval."""
        self._claim(task_id)
        self._active[task_id].close()  # A decision is not a run, so it cannot be cancelled.
        try:
            state = self.get_task(task_id)
            if state is None:
                raise KeyError(task_id)
            if state["status"] != "awaiting_approval":
                raise NotAwaitingApproval("The run has no answer waiting for a decision.")
            pending = state["pending_answer"]
            answer = {"approve": pending, "reject": ""}.get(decision.action)
            if answer is None:
                # The reference list is always rebuilt from the retrieved papers.
                text = decision.text.split("\n## References")[0].strip()
                # A person may word a finding as they see fit; facts are still checked.
                if problem := _answer_problem(state, text, check_wording=False):
                    raise ValueError(problem[1])
                answer = with_references(text, _all_papers(state))
            if self.store and (path := self.store.recording_path(task_id)) and path.is_file():
                Recorder(path).add(
                    {
                        "kind": "decision",
                        "answer": answer_fingerprint(pending),
                        "decision": decision.model_dump(mode="json"),
                    }
                )
            return self._keep(
                {
                    **state,
                    "status": "rejected" if decision.action == "reject" else "completed",
                    "final_response": answer,
                    "pending_answer": "",
                    "metadata": {
                        **state["metadata"],
                        "decision": decision.model_dump(mode="json", exclude={"text"}),
                    },
                }
            )
        finally:
            self._release(task_id)

    def cancel(self, task_id: str) -> bool:
        """Stop a running run now; return False if it is not running or is being published."""
        with self._lock:
            control = self._active.get(task_id)
        return control is not None and control.cancel()

    def running(self) -> list[str]:
        with self._lock:
            return list(self._active)

    def _count_start(self) -> None:
        limit = self.settings.max_live_runs_per_hour
        if self.settings.mock_mode or not limit:
            return
        with self._lock:
            now = monotonic()
            self._starts = [start for start in self._starts if now - start < 3600]
            if len(self._starts) >= limit:
                raise RunsLimited(limit, math.ceil(3600 - (now - self._starts[0])))
            self._starts.append(now)

    def _claim(self, task_id: str) -> None:
        limits = self.settings
        control = (
            RunControl()
            if limits.mock_mode
            else RunControl(
                limits.max_llm_requests_per_run, limits.max_run_tokens, limits.max_run_seconds
            )
        )
        with self._lock:
            if task_id in self._active:
                raise RunNotResumable("The run is still in progress.")
            self._active[task_id] = control

    def _release(self, task_id: str) -> None:
        with self._lock:
            self._active.pop(task_id, None)

    def _execute(
        self, state: WorkflowState, recorder: Recorder | None, *, resumed: bool = False
    ) -> WorkflowState:
        """Run a claimed task inside a trace."""
        task_id = state["task_id"]
        earlier = len(state.get("llm_executions", []))
        token = active_trace_file.set(self.store.trace_path(task_id) if self.store else None)
        try:
            with traced(
                "agenthelm.run", **{"agenthelm.task_id": task_id, "agenthelm.resumed": resumed}
            ) as span:
                result = self._run_steps(state, recorder)
                calls = result.get("llm_executions", [])[earlier:]
                set_known(
                    span,
                    {
                        "agenthelm.status": result["status"],
                        "agenthelm.model_calls": len(calls),
                        "agenthelm.tokens": sum(call.total_tokens or 0 for call in calls),
                    },
                )
                if result["status"] not in FINAL_STATUSES:
                    mark_error(span, result.get("error_category") or "workflow")
                return result
        finally:
            active_trace_file.reset(token)

    def _run_steps(self, state: WorkflowState, recorder: Recorder | None) -> WorkflowState:
        """Keep a snapshot after every step."""
        task_id = state["task_id"]
        config = {"configurable": {"thread_id": task_id}}
        recorder_token = active_recorder.set(recorder)
        control_token = active_control.set(self._active[task_id])
        latest = state
        try:
            for snapshot in self.graph.stream(state, config=config, stream_mode="values"):
                snapshot = _held_for_approval(snapshot)
                if snapshot["status"] in {"completed", "awaiting_approval"}:
                    self.before_publishing()
                    self._active[task_id].close()
                latest = self._keep(snapshot)
                if self.step_seconds and snapshot["status"] not in FINAL_STATUSES:
                    self._active[task_id].wait(self.step_seconds)
            return latest
        except RunStopped as stop:
            if recorder:
                recorder.add(
                    {
                        "kind": "stop",
                        "status": stop.status,
                        "category": stop.category,
                        "message": stop.message,
                    }
                )
            return self._keep(
                {
                    **latest,
                    "status": stop.status,
                    "error": stop.message,
                    "error_category": stop.category,
                }
            )
        finally:
            active_control.reset(control_token)
            active_recorder.reset(recorder_token)
            self._release(task_id)

    def _keep(self, state: WorkflowState) -> WorkflowState:
        self.tasks[state["task_id"]] = state
        if self.store:
            self.store.save(state)
        return state

    def get_task(self, task_id: str) -> WorkflowState | None:
        state = self.tasks.get(task_id)
        # A waiting run may have been decided by another process, such as the command line.
        if self.store and (state is None or state["status"] == "awaiting_approval"):
            state = self.store.load(task_id) or state
        return state


def _papers_from(outputs: list[AgentOutput], task_ids: set[str]) -> list[dict[str, Any]]:
    """Merge the papers that the given research tasks relied on."""
    papers: list[dict[str, Any]] = []
    for output in outputs:
        if output.task_id in task_ids:
            papers = merge_records(papers, selected_evidence(output.structured_data))
    return papers


def _all_papers(state: WorkflowState) -> list[dict[str, Any]]:
    outputs = state.get("agent_outputs", [])
    return _papers_from(outputs, {item.task_id for item in outputs})


def retrieved_papers(state: WorkflowState) -> list[dict[str, Any]]:
    """Return the papers this run relied on."""
    return _all_papers(state)


def _answer_problem(
    state: WorkflowState, text: str, *, check_wording: bool = True
) -> tuple[str, str] | None:
    sources = [source for item in state.get("agent_outputs", []) for source in item.sources]
    return citation_problem(
        text, sources, state["user_request"], _all_papers(state), check_wording=check_wording
    )


def _held_for_approval(state: WorkflowState) -> WorkflowState:
    """Move a finished answer out of ``final_response`` if a person must decide first."""
    if state["status"] != "completed" or not state["metadata"].get("approval_required"):
        return state
    return {
        **state,
        "status": "awaiting_approval",
        "pending_answer": state["final_response"],
        "final_response": "",
    }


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
            may_retry = feedback.decision == ReviewerDecision.REVISION_REQUIRED and not (
                retries_exhausted(task.retry_count, settings.max_retries)
            )
            # Compared with the last rejected draft, not the last draft: a run may have stopped
            # after writing one that was never reviewed.
            draft = {"task_id": task.task_id, "content": output.content.strip()}
            repeated = metadata.get("sent_back") == draft
            # A new search can still change a repeated research answer; nothing else will.
            searching = (
                task.assigned_specialist == Specialist.RESEARCH and feedback.suggested_search_query
            )
            stuck = may_retry and repeated and not searching
            if may_retry and not stuck:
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
                    "metadata": {**metadata, "sent_back": draft},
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
                "error_category": "repeated_output" if stuck else None,
                "error": (
                    "The agent repeated an answer that had already been sent back."
                    if stuck
                    else "Reviewer retries exhausted"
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
            papers = _all_papers(state)
            superseded = frozenset(name for task in subtasks for name in task.dependencies)
            finished = [item for item in outputs if item.task_id not in superseded]
            if (
                not settings.mock_mode
                and len(finished) == 1
                and finished[0].agent_name == Specialist.WRITING.value
                and not _answer_problem(state, finished[0].content)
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
                problem = _answer_problem(state, final)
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

    def specialist_for(state: WorkflowState) -> str:
        current = state.get("current_subtask_id")
        tasks = state.get("subtasks", [])
        return next((t.assigned_specialist.value for t in tasks if t.task_id == current), "unknown")

    builder.add_node("supervisor_planning", traced_step(lambda _: "supervisor", plan_node))
    builder.add_node("plan_validation", validate_plan_node)
    builder.add_node("specialist_execution", traced_step(specialist_for, specialist_node))
    builder.add_node("reviewer_evaluation", traced_step(lambda _: "reviewer", reviewer_node))
    builder.add_node("bounded_failure", failure_node)
    builder.add_node("supervisor_synthesis", traced_step(lambda _: "supervisor", synthesis_node))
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
