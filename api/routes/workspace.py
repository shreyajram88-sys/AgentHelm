"""The app screen and the runs behind it."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StrictFloat, StrictInt, ValidationError

from api.routes.demo import HEADERS, WEB
from api.schemas.task import DecisionRequest
from app.workspace import DeskBusy, RunDesk
from orchestration.graph import NotAwaitingApproval, RunNotResumable, RunsLimited
from orchestration.state import Decision

page_router = APIRouter()
router = APIRouter(prefix="/api", tags=["workspace"])


class NewRun(BaseModel):
    task: str = Field(min_length=1, max_length=20_000)
    mode: Literal["mock", "live"] = "mock"
    require_approval: bool = False


class ToolTrial(BaseModel):
    values: dict[str, Annotated[str, Field(max_length=20_000)] | StrictFloat | StrictInt]


def get_desk(request: Request) -> RunDesk:
    return request.app.state.desk


Desk = Annotated[RunDesk, Depends(get_desk)]


def _refusal(exc: Exception) -> HTTPException:
    """Turn a refusal from the desk or the engine into a reply; other errors are not caught."""
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail="There is no run with that number.")
    if isinstance(exc, DeskBusy | RunsLimited):
        wait = getattr(exc, "retry_after", None)
        headers = {"Retry-After": str(wait)} if wait else None
        return HTTPException(status_code=429, detail=str(exc), headers=headers)
    if isinstance(exc, RunNotResumable | NotAwaitingApproval):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, ValidationError):
        detail = "; ".join(item["msg"] for item in exc.errors())
        return HTTPException(status_code=422, detail=detail)
    return HTTPException(status_code=422, detail=str(exc))


REFUSALS = (KeyError, DeskBusy, RunsLimited, RunNotResumable, NotAwaitingApproval, ValueError)


@page_router.get("/app", include_in_schema=False)
def screen() -> FileResponse:
    return FileResponse(WEB / "workspace.html", headers=HEADERS)


@router.get("/session")
def session(request: Request, desk: Desk) -> dict[str, Any]:
    """What this server offers, so the screen never shows a control that cannot work."""
    settings = desk.settings
    return {"version": request.app.version, "live_available": not settings.mock_mode}


@router.get("/runs")
def list_runs(desk: Desk) -> dict[str, Any]:
    return {"runs": desk.recent()}


@router.post("/runs", status_code=202)
def start_run(payload: NewRun, desk: Desk) -> dict[str, Any]:
    try:
        return desk.describe(desk.start(payload.task, payload.mode, payload.require_approval))
    except REFUSALS as exc:
        raise _refusal(exc) from exc


@router.get("/runs/{number}")
def show_run(number: int, desk: Desk) -> dict[str, Any]:
    try:
        return desk.describe(number)
    except KeyError as exc:
        raise _refusal(exc) from exc


@router.post("/runs/{number}/pause", status_code=202)
def pause_run(number: int, desk: Desk) -> dict[str, Any]:
    """Stop at once. A request already sent may still finish at the provider."""
    try:
        if not desk.pause(number):
            raise RunNotResumable("The run is not working, or is already publishing.")
        return desk.describe(number)
    except REFUSALS as exc:
        raise _refusal(exc) from exc


@router.post("/runs/{number}/resume", status_code=202)
def resume_run(number: int, desk: Desk) -> dict[str, Any]:
    try:
        desk.resume(number)
        return desk.describe(number)
    except REFUSALS as exc:
        raise _refusal(exc) from exc


@router.post("/runs/{number}/decision")
def decide_run(number: int, payload: DecisionRequest, desk: Desk) -> dict[str, Any]:
    try:
        desk.decide(number, Decision(**payload.model_dump()))
        return desk.describe(number)
    except REFUSALS as exc:
        raise _refusal(exc) from exc


@router.delete("/runs/{number}")
def delete_run(number: int, desk: Desk) -> dict[str, int]:
    try:
        desk.delete(number)
    except REFUSALS as exc:
        raise _refusal(exc) from exc
    return {"deleted": number}


@router.get("/dashboard")
def dashboard(desk: Desk) -> dict[str, Any]:
    return desk.dashboard()


@router.get("/storage")
def storage(desk: Desk) -> dict[str, Any]:
    return desk.storage()


@router.get("/tools")
def tools(desk: Desk) -> dict[str, Any]:
    return {"tools": desk.tools()}


@router.post("/tools/{name}")
def try_tool(name: str, payload: ToolTrial, desk: Desk) -> dict[str, Any]:
    """Use a tool directly; its own input checks and time limit apply."""
    try:
        return desk.try_tool(name, payload.values)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="There is no tool with that name.") from exc


@router.get("/evaluator")
def evaluation(desk: Desk) -> dict[str, Any]:
    return desk.evaluation()


@router.post("/evaluator")
def evaluate(desk: Desk) -> dict[str, Any]:
    try:
        return desk.evaluate()
    except DeskBusy as exc:
        raise _refusal(exc) from exc


@router.get("/settings")
def server_settings(desk: Desk) -> dict[str, Any]:
    return desk.server_settings()
