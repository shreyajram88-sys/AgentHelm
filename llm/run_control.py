"""Limits and cancellation for one run, checked before every request it makes."""

import threading
from contextvars import ContextVar
from time import monotonic

from llm.base import LLMExecutionMetadata


class RunStopped(BaseException):
    """Ends a run at once.

    Not an ``Exception``, because agents and providers turn those into retries or ordinary
    failures, and a stopped run must do neither.
    """

    def __init__(self, status: str, category: str, message: str) -> None:
        self.status = status
        self.category = category
        self.message = message
        super().__init__(message)


class RunControl:
    """Counts what a run uses. A limit of 0 is off."""

    def __init__(self, max_requests: int = 0, max_tokens: int = 0, max_seconds: float = 0) -> None:
        self.max_requests = max_requests
        self.max_tokens = max_tokens
        self.max_seconds = max_seconds
        self.requests = 0
        self.tokens = 0  # Only what providers report; rejected replies report nothing.
        self._started = monotonic()
        self._cancelled = threading.Event()

    def cancel(self) -> None:
        self._cancelled.set()

    def check(self, *, upcoming_seconds: float = 0) -> None:
        """Raise ``RunStopped`` if the run may not make another request."""
        if self._cancelled.is_set():
            raise RunStopped("cancelled", "cancelled", "The run was cancelled.")
        if self.max_requests and self.requests >= self.max_requests:
            self._stop("request_limit", f"{self.max_requests} model requests")
        if self.max_tokens and self.tokens >= self.max_tokens:
            self._stop("token_limit", f"{self.max_tokens} tokens")
        elapsed = monotonic() - self._started
        if self.max_seconds and elapsed + upcoming_seconds >= self.max_seconds:
            self._stop("time_limit", f"{self.max_seconds:g} seconds")

    @staticmethod
    def _stop(category: str, limit: str) -> None:
        raise RunStopped("stopped_budget", category, f"The run reached its limit of {limit}.")

    def begin_request(self) -> None:
        self.check()
        self.requests += 1

    def settle(self, requests_before: int, metadata: LLMExecutionMetadata | None) -> None:
        """Add a finished call; providers that did not count their own requests are covered."""
        made = 1 + (metadata.retry_count if metadata else 0)
        self.requests = max(self.requests, requests_before + made)
        self.tokens += (metadata.total_tokens if metadata else None) or 0

    def wait(self, seconds: float) -> None:
        """Sleep unless that would pass the time limit; wake at once when cancelled."""
        self.check(upcoming_seconds=seconds)
        self._cancelled.wait(seconds)
        self.check()


# Set while a run executes, so runs sharing one provider are limited separately.
active_control: ContextVar[RunControl | None] = ContextVar("active_control", default=None)
