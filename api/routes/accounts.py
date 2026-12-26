"""Signing up, in and out, and the checks that every private route uses."""

import logging
import math
import secrets
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel

from api.routes.demo import HEADERS, WEB
from app.accounts import (
    COOKIE,
    SESSION_SECONDS,
    Account,
    Accounts,
    EmailTaken,
    SignUpClosed,
)
from app.limits import visitor_address
from app.mailer import EmailNotSent
from orchestration.graph import RunNotResumable

logger = logging.getLogger(__name__)
# Whether a page may be shown depends on who is signed in, so it is asked for every time.
PAGE_HEADERS = {**HEADERS, "Cache-Control": "no-cache"}
EMAIL_TEXT = """Hello,

Someone asked to set a new password for your AgentHelm account. To choose one, open this link:

{link}

It works once, for 30 minutes. If this was not you, ignore this email: your password stays the same.
"""
page_router = APIRouter(include_in_schema=False)
router = APIRouter(prefix="/api", tags=["accounts"])


def same_site(request: Request, response: Response) -> None:
    """Refuse requests that another website makes in a visitor's name."""
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(status_code=403, detail="Requests from other websites are refused.")
    response.headers["Cache-Control"] = "no-store"


def signed_in(request: Request, _: Annotated[None, Depends(same_site)]) -> Account:
    account = _visitor_account(request)
    if account is None:
        raise HTTPException(status_code=401, detail="Please sign in.")
    return account


User = Annotated[Account, Depends(signed_in)]


def _visitor_account(request: Request) -> Account | None:
    return request.app.state.accounts.signed_in(request.cookies.get(COOKIE))


def _duration(seconds: int) -> str:
    return f"{seconds} seconds" if seconds <= 90 else f"{math.ceil(seconds / 60)} minutes"


def _slow_down(request: Request, kind: str, *who: str) -> None:
    """Count an attempt for each name in ``who`` and refuse it if one has had too many."""
    for name in who:
        if wait := request.app.state.attempts[kind].wait(name):
            raise HTTPException(
                status_code=429,
                detail=f"Too many attempts. Try again in {_duration(wait)}.",
                headers={"Retry-After": str(wait)},
            )


_PASSED_ON = ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-real-ip", "cf-connecting-ip")


def _on_this_computer(request: Request) -> bool:
    """Tell the person running the server from a visitor.

    A tunnel or proxy also connects from this computer, so its headers and address are checked too.
    """
    here = {"127.0.0.1", "::1"}
    return (
        request.client is not None
        and request.client.host in here
        and request.url.hostname in here | {"localhost"}
        and not any(name in request.headers for name in _PASSED_ON)
    )


def _start_session(request: Request, response: Response, account: Account) -> dict[str, str]:
    if _on_this_computer(request):
        request.app.state.accounts.claim(account)
    response.set_cookie(
        COOKIE,
        request.app.state.accounts.open_session(account),
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    return {"email": account.email}


# Checked by hand below, because an automatic refusal would repeat the password in its reply.
class Credentials(BaseModel):
    email: str
    password: str


class NewPassword(BaseModel):
    current: str
    new: str


class Password(BaseModel):
    password: str


class ForgottenPassword(BaseModel):
    email: str


class ResetPassword(BaseModel):
    token: str
    new: str


class AccessKey(BaseModel):
    access_key: str


@page_router.get("/")
def front_door(request: Request) -> RedirectResponse:
    return RedirectResponse("/app" if _visitor_account(request) else "/login")


@page_router.get("/login")
def login_page(request: Request) -> Response:
    if _visitor_account(request):
        return RedirectResponse("/app")
    return FileResponse(WEB / "login.html", headers=PAGE_HEADERS)


@page_router.get("/forgot")
@page_router.get("/reset")
def forgot_page() -> FileResponse:
    """Asks for a link, or for a new password when opened from one."""
    return FileResponse(WEB / "forgot.html", headers=PAGE_HEADERS)


@page_router.get("/app")
def screen(request: Request) -> Response:
    if not _visitor_account(request):
        return RedirectResponse("/login")
    return FileResponse(WEB / "workspace.html", headers=PAGE_HEADERS)


@page_router.get("/manifest.webmanifest")
def manifest() -> FileResponse:
    """The name, icons and colours of the installed app."""
    return FileResponse(
        WEB / "manifest.webmanifest", media_type="application/manifest+json", headers=PAGE_HEADERS
    )


@page_router.get("/sw.js")
def worker() -> FileResponse:
    """Served from the top, because a worker only covers the folder it comes from."""
    return FileResponse(WEB / "sw.js", media_type="text/javascript", headers=PAGE_HEADERS)


@page_router.get("/offline")
def offline_page() -> FileResponse:
    return FileResponse(WEB / "offline.html", headers=PAGE_HEADERS)


@router.get("/welcome")
def welcome(request: Request) -> dict[str, bool]:
    """What the login page may offer."""
    settings = request.app.state.settings
    return {"sign_up_open": settings.open_sign_up, "reset_by_email": settings.can_email()}


@router.post("/sign-up", status_code=201, dependencies=[Depends(same_site)])
def sign_up(payload: Credentials, request: Request, response: Response) -> dict[str, str]:
    state = request.app.state
    if not state.settings.open_sign_up:
        raise HTTPException(status_code=403, detail="This server is not taking new accounts.")
    _slow_down(request, "sign_in", visitor_address(request))
    accounts: Accounts = state.accounts
    try:
        account = accounts.create(payload.email, payload.password)
    except EmailTaken as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except SignUpClosed as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if accounts.count() == 1:
        state.desk.adopt(account.id)  # Runs made before accounts existed.
    return _start_session(request, response, account)


@router.post("/sign-in", dependencies=[Depends(same_site)])
def sign_in(payload: Credentials, request: Request, response: Response) -> dict[str, str]:
    email = payload.email.strip().casefold()[:254]
    _slow_down(request, "sign_in", visitor_address(request), f"email {email}")
    account = request.app.state.accounts.check(email, payload.password)
    if account is None:
        raise HTTPException(status_code=401, detail="The email or password is wrong.")
    return _start_session(request, response, account)


@router.post("/sign-out")
def sign_out(request: Request, response: Response, user: User) -> dict[str, bool]:
    del user
    request.app.state.accounts.close_session(request.cookies[COOKIE])
    response.delete_cookie(COOKIE)
    return {"signed_out": True}


def _confirm(request: Request, user: Account, password: str) -> None:
    _slow_down(request, "confirm", str(user.id))
    if request.app.state.accounts.check(user.email, password) is None:
        raise HTTPException(status_code=403, detail="The current password is wrong.")


@router.post("/password")
def change_password(
    payload: NewPassword, request: Request, response: Response, user: User
) -> dict[str, str]:
    """Change the password and sign out every other device."""
    _confirm(request, user, payload.current)
    try:
        request.app.state.accounts.reset_password(user.email, payload.new)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _start_session(request, response, user)


def _email_link(state: Any, email: str) -> None:
    """Runs after the reply is sent, so its speed does not tell whether the account exists."""
    if not (found := state.accounts.start_reset(email)):
        return
    to, token = found
    # Browsers do not send the part after #, so the token stays out of server logs.
    link = f"{state.settings.public_url}/reset#{token}"
    try:
        state.mailer.send(to, "Set a new AgentHelm password", EMAIL_TEXT.format(link=link))
    except EmailNotSent as exc:
        logger.warning("A password email was not sent: %s", exc)


@router.post("/password/forgot", status_code=202, dependencies=[Depends(same_site)])
def forgot_password(
    payload: ForgottenPassword, request: Request, after: BackgroundTasks
) -> dict[str, bool]:
    """Email a link that sets a new password. The reply is the same for every address."""
    state = request.app.state
    if state.mailer is None:
        raise HTTPException(
            status_code=503,
            detail="This copy cannot send email. On the computer that runs it, use: "
            "python -m app.accounts reset EMAIL",
        )
    email = payload.email.strip().casefold()[:254]
    _slow_down(request, "forgot", visitor_address(request), f"email {email}")
    after.add_task(_email_link, state, email)
    return {"accepted": True}


@router.post("/password/reset", dependencies=[Depends(same_site)])
def reset_password(payload: ResetPassword, request: Request) -> dict[str, bool]:
    """Set a new password with an emailed link. Every device is signed out."""
    _slow_down(request, "sign_in", visitor_address(request))
    try:
        done = request.app.state.accounts.finish_reset(payload.token, payload.new)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not done:
        raise HTTPException(
            status_code=410, detail="This link was already used or has ended. Ask for a new one."
        )
    return {"changed": True}


@router.post("/account/delete")
def delete_account(
    payload: Password, request: Request, response: Response, user: User
) -> dict[str, bool]:
    _confirm(request, user, payload.password)
    try:
        request.app.state.desk.delete_all(user.id)
    except RunNotResumable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    request.app.state.accounts.delete(user)
    response.delete_cookie(COOKIE)
    return {"deleted": True}


@router.post("/owner")
def become_owner(payload: AccessKey, request: Request, user: User) -> dict[str, Any]:
    """Unlock live mode with the server's access key, which only its owner knows."""
    settings = request.app.state.settings
    _slow_down(request, "confirm", str(user.id))
    expected = settings.access_key.get_secret_value() if settings.access_key else ""
    right = secrets.compare_digest(payload.access_key.strip().encode(), expected.encode())
    if settings.mock_mode or not expected or not right:
        raise HTTPException(status_code=403, detail="That is not this server's access key.")
    request.app.state.accounts.make_owner(user)
    return {"owner": True}
