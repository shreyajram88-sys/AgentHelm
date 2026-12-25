"""The public page and the scripted runs behind it. Needs no access key: it can spend nothing."""

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import ValidationError

from api.demo import MAX_CHARS, PRESETS, REQUEST, DemoRequest, paper, run_demo
from app.limits import limit_visitors

WEB = Path(__file__).parent.parent.parent / "web"
HEADERS = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
router = APIRouter(tags=["demo"])


@router.get("/try", include_in_schema=False)
def page() -> FileResponse:
    return FileResponse(WEB / "index.html", headers=HEADERS)


@router.get("/demo")
def examples(request: Request) -> dict[str, Any]:
    """The question, the invented paper and the example drafts shown on the page."""
    return {
        "question": REQUEST,
        "paper": paper(),
        "presets": PRESETS,
        "max_chars": MAX_CHARS,
        "accounts": not request.app.state.settings.page_only,
    }


@router.post("/demo/run", dependencies=[Depends(limit_visitors)])
def run(request: DemoRequest) -> dict[str, Any]:
    """Run the real workflow on a scripted model, using the visitor's text as the first draft."""
    try:
        return run_demo(request)
    except ValidationError as exc:
        detail = "; ".join(item["msg"] for item in exc.errors())
        raise HTTPException(status_code=422, detail=detail) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
