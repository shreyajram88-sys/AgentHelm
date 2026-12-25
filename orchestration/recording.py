"""Records every model and research reply of a run, in order, for exact replay.

Prompts are kept only as fingerprints. A recording has one JSON object per line: a ``run`` header,
then ``llm`` and ``research`` replies, a ``stop`` where a limit or cancellation ended the run, a
``resume`` mark wherever it was continued, and the final ``decision`` if one was needed.
"""

import hashlib
import json
import logging
import re
from collections.abc import Sequence
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from opentelemetry.trace import Span
from pydantic import BaseModel

from llm.base import LLMProvider, LLMResult
from llm.exceptions import LLMExecutionError
from llm.run_control import active_control
from orchestration.tracing import set_known, traced
from research.base import RESULTS_PER_SEARCH, ResearchProvider
from research.crossref import ResearchRetrievalError

logger = logging.getLogger(__name__)
VERSION = 1
# Settings that change which requests a run makes.
RECORDED_SETTINGS = (
    "llm_max_prompt_tokens",
    "max_retries",
    "max_plan_tasks",
)
_TODAY = re.compile(r"Today's date is \d{4}-\d{2}-\d{2}")


def llm_fingerprint(messages: Sequence[Any], agent_name: str, schema: type | None) -> str:
    """Identify a request; the planner's date is left out so replay works on any day."""
    texts = [[role, _TODAY.sub("Today's date is", text)] for role, text in messages]
    return _digest([agent_name, schema.__name__ if schema else None, texts])


def research_fingerprint(query: str, limit: int) -> str:
    return _digest([query, limit])


def answer_fingerprint(text: str) -> str:
    return _digest(text)


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode()).hexdigest()


class Recorder:
    """Appends to one run's file; after a failed write it stops, so gaps cannot go unnoticed."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._working = True

    @classmethod
    def start(
        cls, path: Path, request: str, settings: Any, *, require_approval: bool = False
    ) -> "Recorder":
        recorder = cls(path)
        header = {
            "kind": "run",
            "version": VERSION,
            "request": request,
            "require_approval": require_approval,
            "settings": {name: getattr(settings, name) for name in RECORDED_SETTINGS},
        }
        recorder._write(header, mode="w")
        return recorder

    @classmethod
    def resume(cls, path: Path) -> "Recorder | None":
        """Continue a recording, or return None if the run was never recorded."""
        try:
            data = path.read_bytes()
            complete = data[: data.rfind(b"\n") + 1]
            if not complete:
                return None
            if complete != data:
                path.write_bytes(complete)  # Drop a line cut off when the program stopped.
        except OSError:
            return None
        recorder = cls(path)
        recorder.add({"kind": "resume"})
        return recorder

    def add(self, entry: dict[str, Any]) -> None:
        self._write(entry, mode="a")

    def _write(self, entry: dict[str, Any], *, mode: str) -> None:
        if not self._working:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open(mode, encoding="utf-8", newline="\n") as file:
                file.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except (OSError, TypeError, ValueError) as exc:
            self._working = False
            logger.warning(
                "Recording stopped; this run cannot be replayed",
                extra={"error_type": type(exc).__name__},
            )


# Set while a run executes, so runs sharing one provider keep separate recordings.
active_recorder: ContextVar[Recorder | None] = ContextVar("active_recorder", default=None)


class RecordingLLM:
    def __init__(self, provider: LLMProvider) -> None:
        self.provider = provider
        self.provider_name = provider.provider_name
        self.model_name = provider.model_name

    def generate(
        self,
        messages: Sequence[Any],
        *,
        agent_name: str,
        response_schema: type[BaseModel] | None = None,
        mock_response: Any = None,
    ) -> LLMResult:
        def call() -> LLMResult:
            with traced(
                f"chat {self.model_name}",
                **{
                    "gen_ai.operation.name": "chat",
                    "gen_ai.provider.name": self.provider_name,
                    "gen_ai.request.model": self.model_name,
                    "gen_ai.agent.name": agent_name,
                },
            ) as span:
                return send(span)

        def send(span: Span) -> LLMResult:
            control = active_control.get()
            if control:
                control.check()
                before = control.requests
            metadata = None

            def ask() -> LLMResult:
                return self.provider.generate(
                    messages,
                    agent_name=agent_name,
                    response_schema=response_schema,
                    mock_response=mock_response,
                )

            try:
                result = control.call(ask) if control else ask()
                metadata = result.metadata
                return result
            except LLMExecutionError as exc:
                metadata = exc.metadata
                raise
            finally:
                if metadata:
                    set_known(
                        span,
                        {
                            "gen_ai.usage.input_tokens": metadata.input_tokens,
                            "gen_ai.usage.output_tokens": metadata.output_tokens,
                            "agenthelm.tokens": metadata.total_tokens,
                            "agenthelm.retries": metadata.retry_count,
                            "agenthelm.rate_limit_wait_seconds": metadata.rate_limit_wait_seconds,
                        },
                    )
                if control:
                    control.settle(before, metadata)

        recorder = active_recorder.get()
        if recorder is None:
            return call()
        entry = {
            "kind": "llm",
            "agent_name": agent_name,
            "fingerprint": llm_fingerprint(messages, agent_name, response_schema),
        }
        try:
            result = call()
        except LLMExecutionError as exc:
            entry["error"] = {
                "category": exc.category.value,
                "retryable": exc.retryable,
                "provider_code": exc.provider_code,
                "metadata": exc.metadata.model_dump(mode="json") if exc.metadata else None,
            }
            recorder.add(entry)
            raise
        content = result.content
        entry["content"] = (
            content.model_dump(mode="json") if isinstance(content, BaseModel) else content
        )
        entry["metadata"] = result.metadata.model_dump(mode="json")
        recorder.add(entry)
        return result


class RecordingResearch:
    def __init__(self, provider: ResearchProvider) -> None:
        self.provider = provider

    @property
    def name(self) -> str:
        return self.provider.name

    def search(self, query: str, *, limit: int = RESULTS_PER_SEARCH) -> list[dict[str, Any]]:
        def fetch() -> list[dict[str, Any]]:
            return self.provider.search(query, limit=limit)

        def search() -> list[dict[str, Any]]:
            with traced("search papers") as span:
                records = control.call(fetch) if control else fetch()
                set_known(span, {"agenthelm.papers": len(records)})
                return records

        control = active_control.get()
        recorder = active_recorder.get()
        if recorder is None:
            return search()
        entry = {
            "kind": "research",
            "query": query,
            "fingerprint": research_fingerprint(query, limit),
        }
        try:
            records = search()
        except ResearchRetrievalError as exc:
            recorder.add({**entry, "provider": self.name, "error": str(exc)})
            raise
        recorder.add({**entry, "provider": self.name, "records": records})
        return records
