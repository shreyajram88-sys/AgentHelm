"""OpenTelemetry spans for each run, step, model call and search.

Spans hold names, times, counts and error categories only: never prompts, search terms, answers or
provider messages. Any OpenTelemetry backend can receive them; ``configure_tracing`` also writes
the spans of saved runs next to the run, with nothing sent anywhere.
"""

import json
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor, TracerProvider
from opentelemetry.trace import Span, Status, StatusCode

logger = logging.getLogger(__name__)
# Where the current run's spans are written; None for runs that are not saved.
active_trace_file: ContextVar[Path | None] = ContextVar("active_trace_file", default=None)


class _RunFile(SpanProcessor):
    def on_end(self, span: ReadableSpan) -> None:
        path = active_trace_file.get()
        if path is None or span.context is None:
            return
        line = {
            "name": span.name,
            "trace_id": trace.format_trace_id(span.context.trace_id),
            "span_id": trace.format_span_id(span.context.span_id),
            "parent_id": trace.format_span_id(span.parent.span_id) if span.parent else None,
            "start": span.start_time,
            "end": span.end_time,
            "error": (span.attributes or {}).get("error.type"),
            "attributes": dict(span.attributes or {}),
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as file:
                file.write(json.dumps(line) + "\n")
        except OSError as exc:  # A run must not fail because its trace could not be written.
            logger.warning("Trace could not be written", extra={"error_type": type(exc).__name__})


_run_file = _RunFile()
_configured: set[int] = set()


def configure_tracing() -> None:
    """Write traces of saved runs, keeping any OpenTelemetry setup that is already there."""
    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        provider = TracerProvider()
        trace.set_tracer_provider(provider)
    if id(provider) not in _configured:
        _configured.add(id(provider))
        provider.add_span_processor(_run_file)


def mark_error(span: Span, category: Any) -> None:
    span.set_attribute("error.type", str(getattr(category, "value", category)))
    span.set_status(Status(StatusCode.ERROR))


@contextmanager
def traced(name: str, **attributes: Any) -> Iterator[Span]:
    """Open a span. Errors are recorded by category, because their text may hold private data."""
    tracer = trace.get_tracer("agenthelm")
    with tracer.start_as_current_span(
        name, record_exception=False, set_status_on_exception=False
    ) as span:
        set_known(span, attributes)
        try:
            yield span
        except BaseException as exc:
            mark_error(span, getattr(exc, "category", None) or type(exc).__name__)
            raise


def set_known(span: Span, attributes: dict[str, Any]) -> None:
    for name, value in attributes.items():
        if value is not None:
            span.set_attribute(name, value)


def traced_step(
    agent_for: Callable[[Any], str], step: Callable[[Any], dict[str, Any]]
) -> Callable[[Any], dict[str, Any]]:
    """Wrap a workflow step so that it becomes a span named after the agent doing it."""

    @wraps(step)
    def run(state: Any) -> dict[str, Any]:
        agent = agent_for(state)
        with traced(
            f"invoke_agent {agent}",
            **{"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": agent},
        ) as span:
            update = step(state)
            if update.get("status") == "failed":
                mark_error(span, update.get("error_category") or "workflow")
            if agent == "reviewer":
                decision = update.get("metadata", {}).get("review_decision")
                set_known(span, {"agenthelm.review_decision": decision})
            return update

    return run
