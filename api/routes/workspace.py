"""The app screen and the runs behind it."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, StrictFloat, StrictInt, ValidationError

from api.routes.accounts import User, signed_in
from api.schemas.task import DecisionRequest
from app.accounts import Account
from app.workspace import DeskBusy, NotAllowed, RunDesk
from orchestration.graph import NotAwaitingApproval, RunNotResumable, RunsLimited
from orchestration.state import Decision

router = APIRouter(prefix="/api", tags=["workspace"], dependencies=[Depends(signed_in)])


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
    if isinstance(exc, NotAllowed):
        return HTTPException(status_code=403, detail=str(exc))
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


REFUSALS = (
    KeyError,
    NotAllowed,
    DeskBusy,
    RunsLimited,
    RunNotResumable,
    NotAwaitingApproval,
    ValueError,
)


@router.get("/session")
def session(request: Request, desk: Desk, user: User) -> dict[str, Any]:
    """Who is signed in and what they may do, so no control is offered that cannot work."""
    live = not desk.settings.mock_mode
    most = _most_runs(desk, user)
    return {
        "version": request.app.version,
        "email": user.email,
        "owner": user.owner,
        "runs_left": None if most is None else max(0, most - desk.started(user.id)),
        "live_available": live and user.owner,
        "can_unlock_live": live and not user.owner,
    }


def _most_runs(desk: RunDesk, user: Account) -> int | None:
    """Visitors get a few free runs on the owner's computer; the owner has no limit."""
    return None if user.owner else desk.settings.free_runs or None


def _allow(mode: str, desk: RunDesk, user: Account) -> None:
    """Live runs spend the owner's model allowance, so nobody else may start one."""
    if mode == "live" and desk.settings.mock_mode:
        raise NotAllowed("This server is in mock mode, so live runs are off.")
    if mode == "live" and not user.owner:
        raise NotAllowed("Only the owner of this server can use live mode.")


@router.get("/runs")
def list_runs(desk: Desk, user: User) -> dict[str, Any]:
    return {"runs": desk.recent(user.id)}


@router.post("/runs", status_code=202)
def start_run(payload: NewRun, desk: Desk, user: User) -> dict[str, Any]:
    try:
        _allow(payload.mode, desk, user)
        number = desk.start(
            user.id,
            payload.task,
            payload.mode,
            payload.require_approval,
            _most_runs(desk, user),
        )
        return desk.describe(user.id, number)
    except REFUSALS as exc:
        raise _refusal(exc) from exc


@router.get("/runs/{number}")
def show_run(number: int, desk: Desk, user: User) -> dict[str, Any]:
    try:
        return desk.describe(user.id, number)
    except KeyError as exc:
        raise _refusal(exc) from exc


@router.post("/runs/{number}/pause", status_code=202)
def pause_run(number: int, desk: Desk, user: User) -> dict[str, Any]:
    """Stop at once. A request already sent may still finish at the provider."""
    try:
        if not desk.pause(user.id, number):
            raise RunNotResumable("The run is not working, or is already publishing.")
        return desk.describe(user.id, number)
    except REFUSALS as exc:
        raise _refusal(exc) from exc


@router.post("/runs/{number}/resume", status_code=202)
def resume_run(number: int, desk: Desk, user: User) -> dict[str, Any]:
    try:
        _allow(desk.describe(user.id, number)["mode"], desk, user)
        desk.resume(user.id, number)
        return desk.describe(user.id, number)
    except REFUSALS as exc:
        raise _refusal(exc) from exc


@router.post("/runs/{number}/decision")
def decide_run(number: int, payload: DecisionRequest, desk: Desk, user: User) -> dict[str, Any]:
    try:
        desk.decide(user.id, number, Decision(**payload.model_dump()))
        return desk.describe(user.id, number)
    except REFUSALS as exc:
        raise _refusal(exc) from exc


@router.delete("/runs/{number}")
def delete_run(number: int, desk: Desk, user: User) -> dict[str, int]:
    try:
        desk.delete(user.id, number)
    except REFUSALS as exc:
        raise _refusal(exc) from exc
    return {"deleted": number}


@router.get("/dashboard")
def dashboard(desk: Desk, user: User) -> dict[str, Any]:
    return desk.dashboard(user.id)


@router.get("/storage")
def storage(desk: Desk, user: User) -> dict[str, Any]:
    return desk.storage(user.id)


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
