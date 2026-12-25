"""Task execution endpoints, separate from orchestration internals."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import ValidationError

from api.schemas.task import DecisionRequest, TaskDetailResponse, TaskRequest, TaskResponse
from app.dependencies import get_runtime
from orchestration.graph import (
    DuplicateRun,
    NotAwaitingApproval,
    RunNotResumable,
    RunsLimited,
    WorkflowRuntime,
)
from orchestration.state import Decision, WorkflowState

router = APIRouter(tags=["tasks"])

_PROVIDER_ERROR_STATUS = {
    "authentication": 502,
    "configuration": 503,
    "invalid_model": 502,
    "rate_limit": 503,
    "connection": 503,
    "timeout": 504,
    "malformed_response": 502,
    "provider": 502,
    "research_retrieval": 502,
    "ungrounded_citation": 502,
    "uncited_answer": 502,
    "unsupported_number": 502,
    "misstated_finding": 502,
    "repeated_output": 502,
    "plan_limit": 502,
}


@router.post("/tasks", response_model=TaskResponse, status_code=200)
def create_task(
    payload: TaskRequest,
    runtime: Annotated[WorkflowRuntime, Depends(get_runtime)],
    idempotency_key: Annotated[str | None, Header()] = None,
) -> TaskResponse:
    configured_mode = "mock" if runtime.settings.mock_mode else "live"
    if payload.execution_mode and payload.execution_mode != configured_mode:
        raise HTTPException(
            status_code=409,
            detail="Requested execution mode conflicts with server configuration.",
        )
    try:
        result = runtime.run(
            payload.task,
            idempotency_key=idempotency_key,
            require_approval=payload.require_approval,
        )
    except RunsLimited as exc:
        raise _too_many_runs(exc) from exc
    except DuplicateRun as exc:
        raise HTTPException(
            status_code=409,
            detail={"message": str(exc), "category": "duplicate", "task_id": exc.task_id},
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Workflow execution failed") from exc
    return _task_response(result, configured_mode)


@router.post("/tasks/{task_id}/resume", response_model=TaskResponse)
def resume_task(
    task_id: str, runtime: Annotated[WorkflowRuntime, Depends(get_runtime)]
) -> TaskResponse:
    """Continue a failed or interrupted run from its last approved step."""
    try:
        result = runtime.resume(task_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Task not found") from exc
    except RunsLimited as exc:
        raise _too_many_runs(exc) from exc
    except RunNotResumable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Workflow execution failed") from exc
    return _task_response(result, "mock" if runtime.settings.mock_mode else "live")


def _too_many_runs(exc: RunsLimited) -> HTTPException:
    headers = {"Retry-After": str(exc.retry_after)}
    return HTTPException(status_code=429, detail=str(exc), headers=headers)


def _task_response(result: WorkflowState, configured_mode: str) -> TaskResponse:
    if result["status"] == "failed":
        category = result.get("error_category")
        status_code = _PROVIDER_ERROR_STATUS.get(category, 500)
        raise HTTPException(
            status_code=status_code,
            detail={
                "message": result.get("error") or "Workflow failed.",
                "category": category or "workflow",
                "task_id": result["task_id"],
            },
        )
    return TaskResponse(
        task_id=result["task_id"],
        status=result["status"],
        execution_mode=configured_mode,
        final_response=result.get("final_response", ""),
        pending_answer=result.get("pending_answer", ""),
        error=result.get("error"),
        error_category=result.get("error_category"),
    )


@router.post("/tasks/{task_id}/cancel", status_code=202)
def cancel_task(
    task_id: str, runtime: Annotated[WorkflowRuntime, Depends(get_runtime)]
) -> dict[str, str]:
    """Stop a run now. The provider may still finish a request that was already sent."""
    if not runtime.cancel(task_id):
        if runtime.get_task(task_id) is None:
            raise HTTPException(status_code=404, detail="Task not found")
        raise HTTPException(
            status_code=409, detail="The run is not running, or is already publishing."
        )
    return {"task_id": task_id, "status": "cancelling"}


@router.post("/tasks/{task_id}/decision", response_model=TaskResponse)
def decide_task(
    task_id: str,
    payload: DecisionRequest,
    runtime: Annotated[WorkflowRuntime, Depends(get_runtime)],
) -> TaskResponse:
    """Approve, edit or reject an answer that is waiting for approval."""
    try:
        result = runtime.decide(task_id, Decision(**payload.model_dump()))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Task not found") from exc
    except (NotAwaitingApproval, RunNotResumable) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValidationError as exc:
        detail = "; ".join(item["msg"] for item in exc.errors())
        raise HTTPException(status_code=422, detail=detail) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _task_response(result, "mock" if runtime.settings.mock_mode else "live")


@router.get("/tasks/running")
def list_running(
    runtime: Annotated[WorkflowRuntime, Depends(get_runtime)],
) -> dict[str, list[str]]:
    """List the IDs of runs in progress, for example to cancel one."""
    return {"task_ids": runtime.running()}


@router.get("/tasks/{task_id}", response_model=TaskDetailResponse)
def get_task(
    task_id: str, runtime: Annotated[WorkflowRuntime, Depends(get_runtime)]
) -> TaskDetailResponse:
    result = runtime.get_task(task_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Task not found")
    plan = result.get("subtasks", [])
    return TaskDetailResponse(
        task_id=result["task_id"],
        status=result["status"],
        execution_mode="mock" if runtime.settings.mock_mode else "live",
        final_response=result.get("final_response", ""),
        pending_answer=result.get("pending_answer", ""),
        error=result.get("error"),
        error_category=result.get("error_category"),
        plan=[item.model_dump(mode="json") for item in plan],
        plan_diagnostics={
            "missing_information": result["plan"].missing_information if result.get("plan") else [],
            "assumptions": result["plan"].assumptions if result.get("plan") else [],
        },
        agent_outputs=[item.model_dump(mode="json") for item in result.get("agent_outputs", [])],
        tool_results=result.get("tool_results", []),
        reviewer_feedback=[
            item.model_dump(mode="json") for item in result.get("reviewer_feedback", [])
        ],
        llm_executions=[item.model_dump(mode="json") for item in result.get("llm_executions", [])],
        metadata=result.get("metadata", {}),
    )
