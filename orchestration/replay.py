"""Runs a recording again with no key and no network.

``replay_run`` stops at the first difference. ``recheck`` and ``fork`` carry on with the recorded
replies and report where they no longer fit, so they test this program's own rules, not what a
model would answer now.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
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


Step = tuple[int, str]  # Position in the recording, counted from one, and who asked.


@dataclass(frozen=True)
class RecordedStep:
    number: int
    label: str
    preview: str


@dataclass
class Recheck:
    result: WorkflowState
    changed: list[Step] = field(default_factory=list)  # Reply reused although its request differs.
    skipped: list[Step] = field(default_factory=list)  # Recorded, but no longer asked for.
    stopped: str | None = None  # Why the run could not continue on recorded replies.


@dataclass
class Fork:
    before: Recheck
    after: Recheck


def _label(entry: dict[str, Any]) -> str:
    return {"llm": entry.get("agent_name", ""), "research": "search"}.get(entry["kind"], "resume")


class _Player:
    def __init__(self, entries: list[dict[str, Any]], *, exact: bool = True) -> None:
        self.entries = entries
        self.position = 0
        self.exact = exact
        self.changed: list[Step] = []
        self.skipped: list[Step] = []

    def next_is_resume(self) -> bool:
        remaining = self.entries[self.position :]
        return bool(remaining) and remaining[0]["kind"] == "resume"

    def skip_to_resume(self) -> None:
        """Pass over replies the changed code no longer wants before the next resume, if any."""
        for index in range(self.position, len(self.entries)):
            if self.entries[index]["kind"] == "resume":
                self._skip_to(index)
                return

    def _skip_to(self, index: int) -> None:
        self.skipped += [(i + 1, _label(self.entries[i])) for i in range(self.position, index)]
        self.position = index

    def take(self, kind: str, label: str, fingerprint: str) -> dict[str, Any]:
        if self.next_is_resume():
            raise _Interrupted
        if not self.exact:
            self._skip_to(self._next_for(label))
        step = self.position + 1
        if self.position >= len(self.entries):
            raise _Mismatch(f"The recording ends before the run was finished (step {step}).")
        entry = self.entries[self.position]
        same = entry["kind"] == kind and entry["fingerprint"] == fingerprint
        if not same and self.exact:
            raise _Mismatch(
                f"Step {step} ({label}) differs from the recording; the code or prompts have "
                "changed since. No live request was made."
            )
        if not same:
            self.changed.append((step, label))
        self.position += 1
        return entry

    def _next_for(self, label: str) -> int:
        for index in range(self.position, len(self.entries)):
            if self.entries[index]["kind"] == "resume":
                break
            if _label(self.entries[index]) == label:
                return index
        raise _Mismatch(
            f"The run now needs another {label} reply, which was never recorded, so it stopped "
            "there. No live request was made."
        )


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


def _play(header: dict[str, Any], entries: list[dict[str, Any]], task_id: str, *, exact: bool):
    """Run the workflow on recorded replies; return the last state, the player and any stop."""
    player = _Player(entries, exact=exact)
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
    stopped = None
    resuming = False
    try:
        while True:
            try:
                state = runtime.resume(task_id) if resuming else runtime.run(request, task_id)
                if state["status"] == "completed" and not exact:
                    break
            except _Interrupted:
                pass
            if not exact:
                player.skip_to_resume()
            if not player.next_is_resume():
                break
            player.position += 1
            resuming = True
    except _Mismatch as exc:
        stopped = str(exc)
    except (KeyError, ValueError, RuntimeError):
        raise ReplayError("The recording does not describe a valid run.") from None
    return runtime.get_task(task_id), player, stopped


def replay_run(directory: str | Path, task_id: str) -> WorkflowState:
    """Replay a recorded run, including its failures and resumes, and return its final state."""
    header, entries = _load(RunStore(str(directory)).recording_path(task_id))
    result, player, stopped = _play(header, entries, task_id, exact=True)
    if stopped:
        raise ReplayError(stopped)
    if player.position < len(entries):
        raise ReplayError("Some recorded steps were not used; the code has changed since.")
    return result


def _recheck(header: dict[str, Any], entries: list[dict[str, Any]], task_id: str) -> Recheck:
    result, player, stopped = _play(header, entries, task_id, exact=False)
    unused = [
        (number, _label(entry))
        for number, entry in enumerate(entries, 1)
        if number > player.position and entry["kind"] != "resume"
    ]
    return Recheck(result, player.changed, [*player.skipped, *unused], stopped)


def recheck(directory: str | Path, task_id: str) -> Recheck:
    """Apply the current code to recorded replies even where prompts have changed."""
    header, entries = _load(RunStore(str(directory)).recording_path(task_id))
    return _recheck(header, entries, task_id)


def list_steps(directory: str | Path, task_id: str) -> list[RecordedStep]:
    _, entries = _load(RunStore(str(directory)).recording_path(task_id))
    steps = []
    for number, entry in enumerate(entries, 1):
        reply = next((entry[key] for key in ("content", "records", "error") if key in entry), "")
        text = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
        steps.append(RecordedStep(number, _label(entry), " ".join(text.split())[:100]))
    return steps


def _replaced(value: Any, find: str, replacement: str) -> Any:
    if isinstance(value, str):
        return value.replace(find, replacement)
    if isinstance(value, list):
        return [_replaced(item, find, replacement) for item in value]
    if isinstance(value, dict):
        return {key: _replaced(item, find, replacement) for key, item in value.items()}
    return value


def fork(directory: str | Path, task_id: str, step: int, find: str, replacement: str) -> Fork:
    """Change text in one recorded reply and compare the run with and without the change."""
    header, entries = _load(RunStore(str(directory)).recording_path(task_id))
    if not 1 <= step <= len(entries):
        raise ReplayError(f"The recording has no step {step}.")
    original = entries[step - 1]
    edited = {
        key: _replaced(value, find, replacement) if key in {"content", "records"} else value
        for key, value in original.items()
    }
    if not find or edited == original:
        raise ReplayError(f"That text was not found in the reply of step {step}.")
    changed = [*entries[: step - 1], edited, *entries[step:]]
    return Fork(_recheck(header, entries, task_id), _recheck(header, changed, task_id))
