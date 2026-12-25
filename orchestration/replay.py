"""Runs a recording again with no key and no network.

``replay_run`` stops at the first difference. ``recheck`` and ``fork`` carry on with the recorded
replies and report where they no longer fit, so they test this program's own rules, not what a
model would answer now. A fork may be given ``LiveAnswers`` to ask a real model, but only for steps
whose requests have changed, and only up to a cap.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel

from app.config import Settings
from llm.base import LLMExecutionMetadata, LLMProvider, LLMResult
from llm.exceptions import LLMErrorCategory, LLMExecutionError
from llm.run_control import RunStopped
from orchestration.graph import WorkflowRuntime, build_workflow
from orchestration.recording import (
    RECORDED_SETTINGS,
    VERSION,
    answer_fingerprint,
    llm_fingerprint,
    research_fingerprint,
)
from orchestration.run_store import RunStore
from orchestration.state import Decision, WorkflowState
from research.base import ResearchProvider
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
    stand_in: str | None = None  # Whose original reply stood in for a correction, if any.


@dataclass
class LiveAnswers:
    """Real providers for changed steps. A last call may pass the cap by its own retries."""

    llm: LLMProvider
    research: ResearchProvider
    max_requests: int
    used: int = 0

    def check(self) -> None:
        if self.used >= self.max_requests:
            raise _Mismatch(f"The fork reached its limit of {self.max_requests} live requests.")


@dataclass
class Fork:
    before: Recheck
    after: Recheck


def _label(entry: dict[str, Any]) -> str:
    return {"llm": entry.get("agent_name", ""), "research": "search"}.get(
        entry["kind"], entry["kind"]
    )


class _Player:
    def __init__(
        self,
        entries: list[dict[str, Any]],
        *,
        exact: bool = True,
        stand_in: dict[str, Any] | None = None,
        live: LiveAnswers | None = None,
    ) -> None:
        self.entries = entries
        self.position = 0
        self.exact = exact
        self.stand_in = stand_in
        self.stood_in: str | None = None
        self.live = live
        self.changed: list[Step] = []
        self.skipped: list[Step] = []

    def next_is(self, kind: str) -> bool:
        remaining = self.entries[self.position :]
        return bool(remaining) and remaining[0]["kind"] == kind

    def stop_if_recorded(self) -> None:
        if self.next_is("stop"):
            stop = self.entries[self.position]
            self.position += 1
            raise RunStopped(stop["status"], stop["category"], stop["message"])

    def skip_to(self, kind: str) -> None:
        """Pass over entries the changed code no longer wants before the next ``kind``, if any."""
        for index in range(self.position, len(self.entries)):
            if self.entries[index]["kind"] == kind:
                self._skip_to(index)
                return

    def _skip_to(self, index: int) -> None:
        self.skipped += [(i + 1, _label(self.entries[i])) for i in range(self.position, index)]
        self.position = index

    def take(self, kind: str, label: str, fingerprint: str) -> dict[str, Any] | None:
        """Return the reply to use, or None if a live provider must be asked."""
        if self.next_is("resume"):
            raise _Interrupted
        self.stop_if_recorded()
        if not self.exact:
            index = self._next_for(label, fingerprint if self.live else None)
            if index is None and self.live:
                self.live.check()
                return None
            if index is None and self.stand_in and _label(self.stand_in) == label:
                reply, self.stand_in, self.stood_in = self.stand_in, None, label
                return reply
            if index is None:
                raise _Mismatch(
                    f"The run now needs another {label} reply, which was never recorded, so it "
                    "stopped there. No live request was made."
                )
            self._skip_to(index)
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

    def _next_for(self, label: str, fingerprint: str | None) -> int | None:
        for index in range(self.position, len(self.entries)):
            if self.entries[index]["kind"] not in {"llm", "research"}:
                break
            entry = self.entries[index]
            if _label(entry) == label and fingerprint in (None, entry["fingerprint"]):
                return index
        return None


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
        fingerprint = llm_fingerprint(messages, agent_name, response_schema)
        entry = self.player.take("llm", agent_name, fingerprint)
        if entry is None:
            live = self.player.live
            metadata = None
            try:
                result = live.llm.generate(
                    messages,
                    agent_name=agent_name,
                    response_schema=response_schema,
                    mock_response=mock_response,
                )
                metadata = result.metadata
                return result
            except LLMExecutionError as exc:
                metadata = exc.metadata
                raise
            finally:
                live.used += 1 + (metadata.retry_count if metadata else 0)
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
        if entry is None:  # Crossref has no quota, so searches are not counted.
            research = self.player.live.research
            self.name = research.name
            return research.search(query, limit=limit)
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
    if not set(kinds) <= {"llm", "research", "stop", "resume", "decision"}:
        raise ReplayError("The recording could not be read; it contains unknown steps.")
    return header, entries


def _play(
    header: dict[str, Any],
    entries: list[dict[str, Any]],
    task_id: str,
    *,
    exact: bool,
    stand_in: dict[str, Any] | None = None,
    live: LiveAnswers | None = None,
    save_to: str = "",
):
    """Run the workflow on recorded replies; return the last state, the player and any stop."""
    player = _Player(entries, exact=exact, stand_in=stand_in, live=live)
    try:
        limits = {name: header["settings"][name] for name in RECORDED_SETTINGS}
        request = header["request"]
    except KeyError:
        raise ReplayError("The recording could not be read; it may be damaged.") from None
    # Copying skips the check that live mode has a key: a replay has no use for one.
    settings = Settings(_env_file=None, mock_mode=True).model_copy(
        update={
            **limits,
            "mock_mode": False,
            "run_store_dir": save_to,
            # Recorded stops are repeated where they happened; live forks have their own cap.
            "max_llm_requests_per_run": 0,
            "max_run_tokens": 0,
            "max_run_seconds": 0,
            "max_live_runs_per_hour": 0,
            "require_approval": header.get("require_approval", False),
        }
    )
    runtime = build_workflow(
        settings,
        build_default_registry(settings),
        llm_provider=_ReplayLLM(player),
        research_provider=_ReplayResearch(player),
    )
    runtime.before_publishing = player.stop_if_recorded
    stopped = None
    resuming = False
    try:
        while True:
            try:
                state = runtime.resume(task_id) if resuming else runtime.run(request, task_id)
                if state["status"] == "awaiting_approval":
                    stopped = _decide(runtime, player, state)
                    break
                if state["status"] == "completed" and not exact:
                    break
            except _Interrupted:
                pass
            if not exact:
                player.skip_to("resume")
            if not player.next_is("resume"):
                break
            player.position += 1
            resuming = True
    except _Mismatch as exc:
        stopped = str(exc)
    except (KeyError, ValueError, RuntimeError):
        raise ReplayError("The recording does not describe a valid run.") from None
    return runtime.get_task(task_id), player, stopped


def _decide(runtime: WorkflowRuntime, player: _Player, state: WorkflowState) -> str | None:
    """Apply the recorded decision, but only to the very answer it was made about."""
    if not player.exact:
        player.skip_to("decision")
    if not player.next_is("decision"):
        return None
    entry = player.entries[player.position]
    if entry["answer"] != answer_fingerprint(state["pending_answer"]):
        return "The answer is not the one that was decided on, so it needs a new approval."
    player.position += 1
    runtime.decide(state["task_id"], Decision.model_validate(entry["decision"]))
    return None


def replay_run(directory: str | Path, task_id: str) -> WorkflowState:
    """Replay a recorded run, including its failures and resumes, and return its final state."""
    header, entries = _load(RunStore(str(directory)).recording_path(task_id))
    result, player, stopped = _play(header, entries, task_id, exact=True)
    if stopped:
        raise ReplayError(stopped)
    if player.position < len(entries):
        raise ReplayError("Some recorded steps were not used; the code has changed since.")
    return result


def _recheck(
    header: dict[str, Any], entries: list[dict[str, Any]], task_id: str, **options: Any
) -> Recheck:
    result, player, stopped = _play(header, entries, task_id, exact=False, **options)
    unused = [
        (number, _label(entry))
        for number, entry in enumerate(entries, 1)
        if number > player.position and entry["kind"] in {"llm", "research"}
    ]
    return Recheck(result, player.changed, [*player.skipped, *unused], stopped, player.stood_in)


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


def fork(
    directory: str | Path,
    task_id: str,
    step: int,
    find: str,
    replacement: str,
    *,
    live: LiveAnswers | None = None,
) -> Fork:
    """Change text in one recorded reply and compare the run with and without the change.

    If the change is sent back for correction, the original reply stands in for the corrected one.
    With ``live``, changed steps are asked for real instead, and the result is saved as a new run
    whose ID starts with ``fork-``, because it contains the edited reply.
    """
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
    before = _recheck(header, entries, task_id)
    if live:
        new_id = f"fork-{uuid4()}"
        return Fork(before, _recheck(header, changed, new_id, live=live, save_to=str(directory)))
    return Fork(before, _recheck(header, changed, task_id, stand_in=original))
