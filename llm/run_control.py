"""Limits and cancellation for one run, applied before and during every request it makes."""

import threading
from collections.abc import Callable
from contextvars import ContextVar, copy_context
from time import monotonic
from typing import Any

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
        self.tokens = 0
        self._started = monotonic()
        self._cancelled = threading.Event()
        self._wake = threading.Event()
        self._closed = False
        self._lock = threading.Lock()

    def cancel(self) -> bool:
        """Stop the run; return False if its answer is already being published."""
        with self._lock:
            if self._closed:
                return False
            self._cancelled.set()
        self._wake.set()
        return True

    def close(self) -> None:
        """Mark the point after which the run can no longer be cancelled."""
        with self._lock:
            if not self._cancelled.is_set():
                self._closed = True
                return
        self.check()

    def check(self, *, upcoming_seconds: float = 0, upcoming_tokens: float = 0) -> None:
        """Raise ``RunStopped`` if the run may not make another request."""
        if self._cancelled.is_set():
            raise RunStopped("cancelled", "cancelled", "The run was cancelled.")
        if self.max_requests and self.requests >= self.max_requests:
            self._stop("request_limit", f"{self.max_requests} model requests")
        used_up = self.tokens >= self.max_tokens
        if self.max_tokens and (used_up or self.tokens + upcoming_tokens > self.max_tokens):
            self._stop("token_limit", f"{self.max_tokens} tokens")
        elapsed = monotonic() - self._started
        if self.max_seconds and elapsed + upcoming_seconds >= self.max_seconds:
            self._stop("time_limit", f"{self.max_seconds:g} seconds")

    @staticmethod
    def _stop(category: str, limit: str) -> None:
        raise RunStopped("stopped_budget", category, f"The run reached its limit of {limit}.")

    def begin_request(self, upcoming_tokens: float = 0) -> None:
        self.check(upcoming_tokens=upcoming_tokens)
        self.requests += 1

    def call(self, work: Callable[[], Any]) -> Any:
        """Run ``work``, but leave it behind if the run is cancelled or out of time.

        A request that was already sent cannot be taken back, so its thread is left to end by
        itself and its reply is ignored. Any further request it tries is refused by ``check``.
        """
        self.check()
        wake = self._wake = threading.Event()
        outcome: list[tuple[bool, Any]] = []

        def target() -> None:
            try:
                outcome.append((True, work()))
            except BaseException as exc:
                outcome.append((False, exc))
            wake.set()

        context = copy_context()
        threading.Thread(target=context.run, args=(target,), daemon=True).start()
        while True:
            if self._cancelled.is_set():
                self.check()
            if outcome:
                succeeded, value = outcome[0]
                if succeeded:
                    return value
                raise value
            left = None
            if self.max_seconds:
                left = self.max_seconds - (monotonic() - self._started)
                if left <= 0:
                    self._stop("time_limit", f"{self.max_seconds:g} seconds")
            # Short waits, because Windows ignores Ctrl+C during a long one.
            wake.wait(0.5 if left is None else min(left, 0.5))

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
