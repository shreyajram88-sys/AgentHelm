"""Limits that keep the public page available: runs per visitor, runs in total, request size."""

import math
from collections import deque
from ipaddress import IPv6Address, IPv6Network, ip_address
from threading import Lock
from time import monotonic

from fastapi import HTTPException, Request
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

WINDOW_SECONDS = 60
MAX_BODY_BYTES = 256_000  # The longest task allowed, 20,000 characters, fits in any language.


class VisitorLimit:
    """Counts accepted runs in the last minute, or window, in memory; 0 turns a limit off."""

    def __init__(self, per_visitor: int, total: int, window: float = WINDOW_SECONDS) -> None:
        self.per_visitor = per_visitor
        self.total = total
        self.window = window
        self.accepted: deque[tuple[float, str]] = deque()
        self._lock = Lock()

    def wait(self, address: str) -> int:
        """Accept a run and return 0, or return how many seconds the visitor should wait."""
        if not self.per_visitor and not self.total:
            return 0
        visitor, now = _visitor(address), monotonic()
        with self._lock:
            while self.accepted and now - self.accepted[0][0] >= self.window:
                self.accepted.popleft()
            everyone = [when for when, _ in self.accepted]
            theirs = [when for when, who in self.accepted if who == visitor]
            for limit, times in ((self.per_visitor, theirs), (self.total, everyone)):
                if limit and len(times) >= limit:
                    return max(1, math.ceil(times[-limit] + self.window - now))
            self.accepted.append((now, visitor))
            return 0


def _visitor(address: str) -> str:
    """Group IPv6 addresses by network, because one visitor usually has a whole /64."""
    try:
        parsed = ip_address(address)
    except ValueError:
        return address
    if isinstance(parsed, IPv6Address):
        if parsed.ipv4_mapped:
            return str(parsed.ipv4_mapped)
        return str(IPv6Network((parsed, 64), strict=False))
    return str(parsed)


def visitor_address(request: Request) -> str:
    """Where a request came from, as the host reports it or else as the connection shows it."""
    header = request.app.state.visitor_address_header
    if header and (given := request.headers.get(header)):
        return given.strip()
    return request.client.host if request.client else ""


def limit_visitors(request: Request) -> None:
    """Refuse a run when this visitor, or all visitors together, have run too many."""
    wait = request.app.state.visitor_limit.wait(visitor_address(request))
    if wait:
        raise HTTPException(
            status_code=429,
            detail=f"Too many runs in the last minute. Try again in {wait} seconds.",
            headers={"Retry-After": str(wait)},
        )


class BodyLimit:
    """Refuse large requests by their declared length, before any of the body is read."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = Headers(scope=scope)
            length = headers.get("content-length", "0")
            problem = None
            if "transfer-encoding" in headers:
                problem = (411, "Send the request with a Content-Length.")
            elif not length.isdecimal() or int(length) > MAX_BODY_BYTES:
                problem = (413, "The request is too large.")
            if problem:
                reply = JSONResponse({"detail": problem[1]}, status_code=problem[0])
                await reply(scope, receive, send)
                return
        await self.app(scope, receive, send)
