"""Runs a recording again with no key and no network, stopping at the first difference."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.config import Settings
from llm.base import LLMExecutionMetadata, LLMResult
from llm.exceptions import LLMErrorCategory, LLMExecutionError
from orchestration.graph import build_workflow
from orchestration.recording import (
    RECORDED_SETTINGS,
    VERSION,
    llm_fingerprint,
    research_fingerprint,
)
from orchestration.run_store import RunStore
from orchestration.state import WorkflowState
from research.crossref import ResearchRetrievalError
from tools.registry import build_default_registry


class ReplayError(RuntimeError):
    """The recording is missing, damaged, or does not match the current code."""


# These end the run at once. They are not ``Exception``s, because workflow steps turn those into
# an ordinary failed run, which would hide the difference.
class _Mismatch(BaseException):
    pass


class _Interrupted(BaseException):
    """The recorded run stopped at this point and was resumed."""


class _Player:
    def __init__(self, entries: list[dict[str, Any]]) -> None:
        self.entries = entries
        self.position = 0

    def next_is_resume(self) -> bool:
        remaining = self.entries[self.position :]
        return bool(remaining) and remaining[0]["kind"] == "resume"

    def take(self, kind: str, label: str, fingerprint: str) -> dict[str, Any]:
        if self.next_is_resume():
            raise _Interrupted
        step = self.position + 1
        if self.position >= len(self.entries):
            raise _Mismatch(f"The recording ends before the run was finished (step {step}).")
        entry = self.entries[self.position]
        if entry["kind"] != kind or entry["fingerprint"] != fingerprint:
            raise _Mismatch(
                f"Step {step} ({label}) differs from the recording; the code or prompts have "
                "changed since. No live request was made."
            )
        self.position += 1
        return entry


class _ReplayLLM:
    provider_name = "replay"
    model_name = "replay"

    def __init__(self, player: _Player) -> None:
        self.player = player

    def generate(
        self,
        messages: Sequence[Any],
        *,
        agent_name: str,
        response_schema: type[BaseModel] | None = None,
        mock_response: Any = None,
    ) -> LLMResult:
        del mock_response
        fingerprint = llm_fingerprint(messages, agent_name, response_schema)
        entry = self.player.take("llm", agent_name, fingerprint)
        if error := entry.get("error"):
            metadata = error["metadata"]
            raise LLMExecutionError(
                LLMErrorCategory(error["category"]),
                retryable=error["retryable"],
                provider_code=error["provider_code"],
                metadata=LLMExecutionMetadata.model_validate(metadata) if metadata else None,
            )
        content = entry["content"]
        return LLMResult(
            content=response_schema.model_validate(content) if response_schema else content,
            metadata=LLMExecutionMetadata.model_validate(entry["metadata"]),
        )


class _ReplayResearch:
    name = "replay"  # Replaced by the recorded name before anything reads it.

    def __init__(self, player: _Player) -> None:
        self.player = player

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        entry = self.player.take("research", "search", research_fingerprint(query, limit))
        self.name = entry["provider"]
        if "error" in entry:
            raise ResearchRetrievalError(entry["error"])
        return entry["records"]


def _load(path: Path | None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if path is None or not path.is_file():
        raise ReplayError("No recording was found for that run.")
    try:
        header, *entries = [
            json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
        ]
        version, kinds = header["version"], [entry["kind"] for entry in entries]
    except (OSError, ValueError, KeyError, TypeError):
        raise ReplayError("The recording could not be read; it may be damaged.") from None
    if version != VERSION:
        raise ReplayError(f"Recording version {version} is not supported.")
    if not set(kinds) <= {"llm", "research", "resume"}:
        raise ReplayError("The recording could not be read; it contains unknown steps.")
    return header, entries


def replay_run(directory: str | Path, task_id: str) -> WorkflowState:
    """Replay a recorded run, including its failures and resumes, and return its final state."""
    header, entries = _load(RunStore(str(directory)).recording_path(task_id))
    player = _Player(entries)
    try:
        limits = {name: header["settings"][name] for name in RECORDED_SETTINGS}
        request = header["request"]
    except KeyError:
        raise ReplayError("The recording could not be read; it may be damaged.") from None
    # Copying skips the check that live mode has a key: a replay has no use for one.
    settings = Settings(_env_file=None, mock_mode=True).model_copy(
        update={**limits, "mock_mode": False, "run_store_dir": ""}
    )
    runtime = build_workflow(
        settings,
        build_default_registry(settings),
        llm_provider=_ReplayLLM(player),
        research_provider=_ReplayResearch(player),
    )
    result = None
    resuming = False
    try:
        while True:
            try:
                result = runtime.resume(task_id) if resuming else runtime.run(request, task_id)
            except _Interrupted:
                pass
            if not player.next_is_resume():
                break
            player.position += 1
            resuming = True
    except _Mismatch as exc:
        raise ReplayError(str(exc)) from None
    except (KeyError, ValueError, RuntimeError):
        raise ReplayError("The recording does not describe a valid run.") from None
    if player.position < len(entries):
        raise ReplayError("Some recorded steps were not used; the code has changed since.")
    return result
