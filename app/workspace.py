"""The run desk behind the app screen: starts runs in the background and describes them."""

import logging
import math
import re
import sqlite3
import threading
import time
from concurrent.futures import Future
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from app.config import Settings
from app.database import Database, Postgres, SqliteFile
from app.sample import SampleModel
from evals.scenarios import SCENARIOS, run_all
from evals.scripted import ScriptedPaper, runtime_for
from evals.wordings import ABSTRACT
from orchestration.graph import RunNotResumable, WorkflowRuntime, build_workflow, retrieved_papers
from orchestration.state import Decision, TaskStatus, WorkflowState
from tools.registry import build_default_registry

logger = logging.getLogger(__name__)
Mode = Literal["mock", "live"]
MAX_ACTIVE_RUNS = 3  # For one person.
MAX_ACTIVE_TOTAL = 9
MAX_SAVED_RUNS = 200  # For one person, to protect the server's disk.
AGENTS = ("supervisor", "research", "analysis", "writing", "reviewer")
_COLUMNS = """
    "user" INTEGER NOT NULL, number INTEGER NOT NULL,
    task_id TEXT NOT NULL UNIQUE, mode TEXT NOT NULL, title TEXT NOT NULL, created TEXT NOT NULL,
    seconds DOUBLE PRECISION NOT NULL DEFAULT 0, UNIQUE ("user", number));
CREATE TABLE IF NOT EXISTS last_numbers ("user" INTEGER PRIMARY KEY, number INTEGER NOT NULL);
"""
_SQLITE = f"CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, {_COLUMNS}"
# Hosts with an online database lose their files, so the files of each run are kept in it too.
_POSTGRES = (
    "CREATE TABLE IF NOT EXISTS runs "
    f"(id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY, {_COLUMNS}"
    "CREATE TABLE IF NOT EXISTS saved_files "
    "(name TEXT PRIMARY KEY, task_id TEXT NOT NULL, data BYTEA NOT NULL);"
)
_NOBODY = 0  # Owns runs made before accounts existed.
# What a saved status means to a person; anything else is a step in progress.
_STATUS = {
    "completed": "completed",
    "rejected": "rejected",
    "awaiting_approval": "awaiting_approval",
    "failed": "failed",
    "stopped_budget": "failed",
}

_SPECIALIST_AT_WORK = {"executing", "revision_required"}


class NotAllowed(RuntimeError):
    """The person may not do this."""


class NoRunsLeft(NotAllowed):
    """A visitor has used every free run."""


class DeskBusy(RuntimeError):
    """Too many runs are working already."""


class RunDesk:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.folder = Path(settings.workspace_dir)
        address = settings.database_address()
        self._files_can_vanish = bool(address)
        self._database: Database = (
            Postgres(address, _POSTGRES)
            if address
            else SqliteFile(self.folder / "runs.db", _SQLITE, _add_owners)
        )
        self._runtimes: dict[str, WorkflowRuntime] = {}
        self._working: dict[str, tuple[float, threading.Thread, int]] = {}
        self._lock = threading.RLock()
        self._evaluating = threading.Lock()
        self._evaluation: dict[str, Any] | None = None
        self._tools = build_default_registry(settings)

    # Runs ---------------------------------------------------------------------------------

    def started(self, user: int) -> int:
        """How many runs a person has ever started, deleted ones included."""
        rows = self._rows('SELECT number FROM last_numbers WHERE "user" = ?', user)
        return rows[0]["number"] if rows else 0

    def start(
        self,
        user: int,
        task: str,
        mode: Mode,
        require_approval: bool = False,
        most: int | None = None,
    ) -> int:
        """Start a run and return its number, once the engine has accepted it.

        ``most`` is how many runs this person may ever start.
        """
        if len(self._rows('SELECT 1 FROM runs WHERE "user" = ?', user)) >= MAX_SAVED_RUNS:
            raise DeskBusy(f"You have {MAX_SAVED_RUNS} saved runs. Delete some to start another.")
        runtime = self._runtime(mode)
        task_id = uuid4().hex
        words = " ".join(task.split())
        title = words if len(words) <= 80 else f"{words[:79]}…"
        with self._lock:
            if most is not None and self.started(user) >= most:
                raise NoRunsLeft(
                    f"You have used your {most} free runs. Get your own AgentHelm to continue."
                )
            self._launch(
                user,
                mode,
                runtime,
                task_id,
                lambda: runtime.run(task, task_id, require_approval=require_approval),
                accepted=lambda: runtime.get_task(task_id) is not None,
            )
            [last] = self._database.write(
                'INSERT INTO last_numbers ("user", number) VALUES (?, 1) '
                'ON CONFLICT ("user") DO UPDATE SET number = last_numbers.number + 1 '
                "RETURNING number",
                user,
            )
            self._database.write(
                'INSERT INTO runs ("user", number, task_id, mode, title, created) '
                "VALUES (?, ?, ?, ?, ?, ?)",
                user,
                last["number"],
                task_id,
                mode,
                title,
                datetime.now(UTC).isoformat(),
            )
            return last["number"]

    def resume(self, user: int, number: int) -> None:
        run = self._run(user, number)
        runtime = self._runtime(run["mode"])
        with self._lock:
            if self._status(run, runtime) not in {"paused", "failed"}:
                raise RunNotResumable("Only a paused or failed run can be resumed.")
            before = runtime.get_task(run["task_id"])
            self._launch(
                user,
                run["mode"],
                runtime,
                run["task_id"],
                lambda: runtime.resume(run["task_id"]),
                accepted=lambda: runtime.get_task(run["task_id"]) is not before,
            )

    def pause(self, user: int, number: int) -> bool:
        run = self._run(user, number)
        return self._runtime(run["mode"]).cancel(run["task_id"])

    def decide(self, user: int, number: int, decision: Decision) -> None:
        run = self._run(user, number)
        self._bring_back_files(run)
        self._runtime(run["mode"]).decide(run["task_id"], decision)
        self._keep_files(run["mode"], run["task_id"])

    def close(self) -> None:
        """Stop every run where it is; each can be resumed later."""
        for runtime in list(self._runtimes.values()):
            for task_id in runtime.running():
                runtime.cancel(task_id)
        for _, thread, _ in list(self._working.values()):
            thread.join(timeout=5)
        self._database.close()

    def _launch(
        self,
        user: int,
        mode: str,
        runtime: WorkflowRuntime,
        task_id: str,
        work: Any,
        accepted: Any,
    ) -> None:
        if len(self._working) >= MAX_ACTIVE_TOTAL:
            raise DeskBusy("The server is busy. Try again in a minute.")
        if sum(who == user for _, _, who in self._working.values()) >= MAX_ACTIVE_RUNS:
            raise DeskBusy(f"{MAX_ACTIVE_RUNS} runs are already working. Wait or pause one.")
        outcome: Future[WorkflowState] = Future()
        began = time.monotonic()

        def target() -> None:
            try:
                outcome.set_result(work())
            except BaseException as exc:
                outcome.set_exception(exc)
            finally:
                with self._lock:
                    try:
                        self._add_seconds(task_id, time.monotonic() - began)
                        self._keep_files(mode, task_id)
                    except Exception as exc:
                        logger.error(
                            "A run could not be saved in the database",
                            extra={"task_id": task_id, "error_type": type(exc).__name__},
                        )
                    finally:
                        self._working.pop(task_id, None)

        thread = threading.Thread(target=target, daemon=True)
        self._working[task_id] = (began, thread, user)
        thread.start()
        # Refusals, such as an empty task or the hourly limit, are raised to the caller.
        while not outcome.done() and not accepted():
            time.sleep(0.005)
        if outcome.done() and (refusal := outcome.exception()):
            raise refusal

    def _runtime(self, mode: str) -> WorkflowRuntime:
        with self._lock:
            if mode not in self._runtimes:
                folder = str(self.folder / mode)
                if mode == "mock":
                    runtime = runtime_for(
                        SampleModel(), folder, ScriptedPaper(ABSTRACT), max_live_runs_per_hour=0
                    )
                    runtime.step_seconds = self.settings.mock_step_seconds
                else:
                    if self.settings.mock_mode:
                        raise RunNotResumable("This server is in mock mode, so live runs are off.")
                    settings = self.settings.model_copy(update={"run_store_dir": folder})
                    runtime = build_workflow(settings, build_default_registry(settings))
                self._runtimes[mode] = runtime
            return self._runtimes[mode]

    def delete(self, user: int, number: int) -> None:
        """Remove a run and every file saved for it."""
        with self._lock:
            run = self._run(user, number)
            if run["task_id"] in self._working:
                raise RunNotResumable("Pause the run before deleting it.")
            for path in self._files(run):
                path.unlink(missing_ok=True)
            if runtime := self._runtimes.get(run["mode"]):
                runtime.tasks.pop(run["task_id"], None)
            if self._files_can_vanish:
                self._database.write("DELETE FROM saved_files WHERE task_id = ?", run["task_id"])
            self._database.write("DELETE FROM runs WHERE id = ?", run["id"])

    def delete_all(self, user: int) -> None:
        """Remove everything a person saved, for when their account is deleted."""
        with self._lock:
            if any(who == user for _, _, who in self._working.values()):
                raise RunNotResumable("Pause your working runs first.")
            for row in self._rows('SELECT number FROM runs WHERE "user" = ?', user):
                self.delete(user, row["number"])

    def _files(self, run: Any) -> list[Path]:
        self._bring_back_files(run)
        # The ID was made by this class, so it cannot name other files.
        return sorted((self.folder / run["mode"]).glob(f"{run['task_id']}.*"))

    # Other pages --------------------------------------------------------------------------

    def dashboard(self, user: int) -> dict[str, Any]:
        runs = []
        for row in self._rows('SELECT * FROM runs WHERE "user" = ? ORDER BY number DESC', user):
            state = self._state(row)
            reviews = state["reviewer_feedback"] if state else []
            calls = state["llm_executions"] if state else []
            runs.append(
                {
                    **self._summary(row),
                    "seconds": math.floor(row["seconds"]),
                    "iteration": state["retry_count"] + 1 if state else 1,
                    "sent_back": sum(item.decision.value != "APPROVED" for item in reviews),
                    "tokens": sum(call.total_tokens or 0 for call in calls),
                }
            )
        return {
            "runs": runs,
            "totals": {
                "runs": len(runs),
                "completed": sum(run["status"] == "completed" for run in runs),
                "waiting": sum(run["status"] == "awaiting_approval" for run in runs),
                "sent_back": sum(run["sent_back"] for run in runs),
                "tokens": sum(run["tokens"] for run in runs),
            },
        }

    def storage(self, user: int) -> dict[str, Any]:
        runs = [
            {**self._summary(row), "bytes": sum(path.stat().st_size for path in self._files(row))}
            for row in self._rows('SELECT * FROM runs WHERE "user" = ? ORDER BY number DESC', user)
        ]
        return {
            "bytes": sum(run["bytes"] for run in runs),
            "runs": runs,
        }

    def tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "agents": sorted(tool.authorized_agents),
                "timeout": tool.timeout_seconds,
                "fields": [
                    {"name": name, "type": field.get("type", "string")}
                    for name, field in tool.input_schema.model_json_schema()["properties"].items()
                ],
            }
            for tool in self._tools.tools()
        ]

    def try_tool(self, name: str, values: dict[str, Any]) -> dict[str, Any]:
        tool = next((item for item in self._tools.tools() if item.name == name), None)
        if tool is None:
            raise KeyError(name)
        return tool.run(values, min(tool.authorized_agents)).model_dump(mode="json")

    def evaluation(self) -> dict[str, Any]:
        return {"result": self._evaluation, "tests": len(SCENARIOS)}

    def evaluate(self) -> dict[str, Any]:
        """Run every fault test; they use scripted replies in a temporary folder."""
        if not self._evaluating.acquire(blocking=False):
            raise DeskBusy("The fault tests are already running. The result will appear here.")
        try:
            began = time.monotonic()
            results = run_all()
            groups: dict[str, list[bool]] = {}
            for item in results:
                groups.setdefault(item.scenario.group, []).append(item.handled)
            self._evaluation = {
                "finished": datetime.now(UTC).isoformat(),
                "seconds": round(time.monotonic() - began, 1),
                "handled": sum(item.handled for item in results),
                "total": len(results),
                "groups": [
                    {"group": name, "handled": sum(items), "total": len(items)}
                    for name, items in groups.items()
                ],
                "missed": [
                    {
                        "group": item.scenario.group,
                        "name": item.scenario.name,
                        "handled": False,
                        "known": item.as_expected,
                    }
                    for item in results
                    if not item.handled
                ],
            }
            return self.evaluation()
        finally:
            self._evaluating.release()

    def server_settings(self) -> dict[str, Any]:
        """What the server is set to. Keys are reported only as set or not set."""
        used = self.settings
        groq = used.llm_provider == "groq"
        key = used.groq_api_key if groq else used.openai_api_key
        text = key.get_secret_value().strip() if key else ""
        return {
            "live_available": not used.mock_mode,
            "provider": used.llm_provider,
            "model": used.groq_model if groq else used.openai_model or used.model_name,
            "key_set": bool(text) and not text.lower().startswith("your-"),
            "max_requests": used.max_llm_requests_per_run,
            "max_tokens": used.max_run_tokens,
            "max_seconds": used.max_run_seconds,
            "max_live_runs_per_hour": used.max_live_runs_per_hour,
            "max_retries": used.max_retries,
            "always_ask": used.require_approval,
        }

    # Numbers and titles -------------------------------------------------------------------

    def adopt(self, user: int) -> None:
        """Give the runs made before accounts existed to the first account."""
        if not self._rows('SELECT 1 FROM runs WHERE "user" = ?', _NOBODY):
            return
        with self._lock:
            self._database.write('UPDATE runs SET "user" = ? WHERE "user" = ?', user, _NOBODY)
            [last] = self._rows('SELECT MAX(number) AS number FROM runs WHERE "user" = ?', user)
            self._database.write(
                'INSERT INTO last_numbers ("user", number) VALUES (?, ?)', user, last["number"]
            )

    def _rows(self, query: str, *values: Any) -> list[Any]:
        return self._database.read(query, *values)

    def _run(self, user: int, number: int) -> Any:
        rows = self._rows('SELECT * FROM runs WHERE "user" = ? AND number = ?', user, number)
        if not rows:
            raise KeyError(number)
        return rows[0]

    def _add_seconds(self, task_id: str, seconds: float) -> None:
        self._database.write(
            "UPDATE runs SET seconds = seconds + ? WHERE task_id = ?", seconds, task_id
        )

    # Files on a host that loses them ------------------------------------------------------

    def _keep_files(self, mode: str, task_id: str) -> None:
        if not self._files_can_vanish:
            return
        for path in (self.folder / mode).glob(f"{task_id}.*"):
            self._database.write(
                "INSERT INTO saved_files (name, task_id, data) VALUES (?, ?, ?) "
                "ON CONFLICT (name) DO UPDATE SET data = excluded.data",
                path.name,
                task_id,
                path.read_bytes(),
            )

    def _bring_back_files(self, run: Any) -> None:
        folder = self.folder / run["mode"]
        if (
            not self._files_can_vanish
            or run["task_id"] in self._working
            or (folder / f"{run['task_id']}.json").is_file()
        ):
            return
        for row in self._rows("SELECT * FROM saved_files WHERE task_id = ?", run["task_id"]):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / Path(row["name"]).name).write_bytes(row["data"])

    # Descriptions -------------------------------------------------------------------------

    def recent(self, user: int, limit: int = 20) -> list[dict[str, Any]]:
        rows = self._rows(
            'SELECT * FROM runs WHERE "user" = ? ORDER BY number DESC LIMIT ?', user, limit
        )
        return [self._summary(row) for row in rows]

    def _state(self, run: Any) -> WorkflowState | None:
        self._bring_back_files(run)
        if run["mode"] == "live" and self.settings.mock_mode:
            from orchestration.run_store import RunStore

            return RunStore(str(self.folder / "live")).load(run["task_id"])
        return self._runtime(run["mode"]).get_task(run["task_id"])

    def _status(self, run: Any, runtime: WorkflowRuntime | None = None) -> str:
        if run["task_id"] in self._working:
            return "running"
        state = self._state(run)
        # Not working and not finished: paused, or the server stopped during a step.
        return _STATUS.get(state["status"], "paused") if state else "failed"

    def _summary(self, run: Any) -> dict[str, Any]:
        return {
            "number": run["number"],
            "title": run["title"],
            "mode": run["mode"],
            "created": run["created"],
            "status": self._status(run),
        }

    def describe(self, user: int, number: int) -> dict[str, Any]:
        """Everything the screen shows about one run."""
        with self._lock:
            run = self._run(user, number)
            summary = self._summary(run)
            state = self._state(run)
            working = self._working.get(run["task_id"])
        seconds = run["seconds"] + (time.monotonic() - working[0] if working else 0)
        if state is None:
            return {**summary, "error": "The saved run could not be read.", "stages": []}
        calls = state["llm_executions"]
        tokens = sum(call.total_tokens or 0 for call in calls)
        limits = self.settings
        text = state["final_response"] or state["pending_answer"]
        papers = retrieved_papers(state)
        output = _output(state, text)
        return {
            **summary,
            "request": state["user_request"],
            "seconds": math.floor(seconds),
            "tokens": tokens,
            "model": calls[-1].model if calls and run["mode"] == "live" else "",
            "limits": {
                "tokens": limits.max_run_tokens,
                "requests": limits.max_llm_requests_per_run,
                "seconds": limits.max_run_seconds,
            },
            "approval_required": bool(state["metadata"].get("approval_required")),
            "iteration": state["retry_count"] + 1,
            "stages": _stages(state, summary["status"], run["mode"]),
            "sent_back": [
                item.feedback
                for item in state["reviewer_feedback"]
                if item.decision.value != "APPROVED"
            ],
            "output": output,
            "citations": [
                {
                    "doi": paper["doi"],
                    "authors": _short_authors(paper.get("authors") or []),
                    "title": paper.get("title", ""),
                }
                for paper in papers
                if paper.get("doi") and paper["doi"].casefold() in output["text"].casefold()
            ],
            "error": state["error"],
        }


def _add_owners(database: sqlite3.Connection) -> None:
    """Bring a run list from before accounts into today's form, keeping every number."""
    columns = {row["name"] for row in database.execute("PRAGMA table_info(runs)")}
    if not columns or "user" in columns:
        return
    database.executescript(
        f"BEGIN; ALTER TABLE runs RENAME TO old_runs; {_SQLITE}"
        'INSERT INTO runs ("user", number, task_id, mode, title, created, seconds) '
        f"SELECT {_NOBODY}, number, task_id, mode, title, created, seconds FROM old_runs;"
        "DROP TABLE old_runs; COMMIT;"
    )


def _short_authors(authors: list[str]) -> str:
    if not authors:
        return ""
    family = authors[0].split()[-1]
    return f"{family} et al." if len(authors) > 1 else family


def _output(state: WorkflowState, answer: str) -> dict[str, Any]:
    """The answer, or the newest draft while there is none."""
    if answer:
        return {"kind": "answer", "version": 0, "text": answer}
    for agent in ("writing", "analysis", "research"):
        for item in reversed(state["agent_outputs"]):
            if item.agent_name == agent:
                return {"kind": agent, "version": item.revision + 1, "text": item.content}
    return {"kind": "none", "version": 0, "text": ""}


def _active_agent(state: WorkflowState) -> str:
    """Who works next, judged from the last finished step."""
    status = state["status"]
    if status == "awaiting_review":
        return "reviewer"
    # Every other step, including publishing, belongs to the supervisor.
    return state["current_agent"] if status in _SPECIALIST_AT_WORK else "supervisor"


def _stages(state: WorkflowState, status: str, mode: str) -> list[dict[str, str]]:
    outputs = {item.agent_name: item for item in state["agent_outputs"]}
    reviews = [item.decision.value == "APPROVED" for item in state["reviewer_feedback"]]
    active = _active_agent(state) if status == "running" else ""
    stages = []
    for agent in AGENTS:
        tasks = [item for item in state["subtasks"] if item.assigned_specialist.value == agent]
        done = bool(tasks) and all(item.status == TaskStatus.COMPLETED for item in tasks)
        output = outputs.get(agent)
        if agent == "supervisor":
            done = bool(state["subtasks"])
            count = len(state["subtasks"])
            title = f"Plan with {count} step{'s' * (count != 1)}" if count else "Planning"
            detail = "Published the answer" if status == "completed" else "Coordinates the agents"
        elif agent == "reviewer":
            done = (
                status == "completed"
                or bool(reviews)
                and all(item.status == TaskStatus.COMPLETED for item in state["subtasks"])
            )
            title = f"{sum(reviews)} approved" if reviews else "Awaiting draft"
            if back := len(reviews) - sum(reviews):
                title += f", {back} sent back"
            detail = "Quality and citation check"
        elif output is None:
            title = {"research": "Finding papers", "analysis": "Comparing results"}.get(
                agent, "Writing a draft"
            )
            title = title if agent == active else "Waiting"
            detail = "" if tasks or not state["subtasks"] else "Not needed for this plan"
        else:
            title, detail = _specialist_text(agent, output, tasks, mode)
        # A finished stage that is working again shows as active.
        condition = "active" if agent == active else "done" if done else "waiting"
        if status == "failed" and not active and agent == _stopped_at(state):
            condition = "failed"
        stages.append({"agent": agent, "state": condition, "title": title, "detail": detail})
    return stages


def _stopped_at(state: WorkflowState) -> str:
    if not state["subtasks"]:
        return "supervisor"
    unfinished = [item for item in state["subtasks"] if item.status != TaskStatus.COMPLETED]
    return unfinished[0].assigned_specialist.value if unfinished else "supervisor"


def _specialist_text(agent: str, output: Any, tasks: list[Any], mode: str) -> tuple[str, str]:
    if agent == "research":
        count = len(set(output.sources))
        source = "Crossref" if mode == "live" else "sample"
        query = next((item.search_query for item in tasks if item.search_query), "")
        return f"{count} {source} paper{'s' * (count != 1)} found", f"Query: {query}" * bool(query)
    written = output.llm_metadata.output_tokens if output.llm_metadata else None
    words = len(re.findall(r"\w+", output.content))
    size = f"{written:,} tokens generated" if written else f"{words} words written"
    return ("Comparison" if agent == "analysis" else "Draft") + f" v{output.revision + 1}", size
