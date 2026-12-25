"""Runs for the public page: the real workflow and checks, with a scripted model and paper.

Visitors supply the writer's first draft. Each request is a complete run in a temporary folder, so
nothing is kept between requests and nothing can reach the live model.
"""

import json
import tempfile
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from evals.scripted import DOI, ScriptedModel, ScriptedPaper, runtime_for
from evals.wordings import ABSTRACT
from orchestration.state import Decision, WorkflowState

REQUEST = "Do automatic checks make AI answers more reliable?"
CORRECT = f"Checks reduced errors by 41.5% and raised accuracy from 0.62 to 0.78 ({DOI})."
WRITING_CALL = 6  # Plan, research, review, analysis and review come first.
MAX_CHARS = 1500
Outcome = Literal[
    "done", "approved", "sent_back", "interrupted", "failed", "kept", "waiting", "decided"
]


def _preset(id_: str, label: str, draft: str, expect: str = "sent_back") -> dict[str, Any]:
    mistake = id_ != "correct"
    return {"id": id_, "label": label, "draft": draft, "expect": expect, "is_mistake": mistake}


PRESETS = [
    _preset("citation", "Invented citation", "Checks reduced errors by 41.5% (10.9999/invented)."),
    _preset("number", "Wrong number", f"Checks reduced errors by 95% ({DOI})."),
    _preset("reversed", "Reversed finding", f"Checks made errors more common ({DOI})."),
    _preset("hype", "Exaggeration", f"Checks eliminate all errors ({DOI})."),
    _preset("correct", "Correct draft", CORRECT, "published"),
    _preset("missed", "One it misses", f"Checks are astonishingly effective ({DOI}).", "published"),
]


class DemoDecision(BaseModel):
    action: Literal["approve", "edit", "reject"]
    reason: str = Field(default="", max_length=300)
    text: str = Field(default="", max_length=MAX_CHARS)


class DemoRequest(BaseModel):
    draft: str = Field(min_length=1, max_length=MAX_CHARS)
    approval: bool = False
    crash: bool = False
    decision: DemoDecision | None = None

    @model_validator(mode="after")
    def only_a_held_answer_can_be_decided(self) -> "DemoRequest":
        if self.decision and not self.approval:
            raise ValueError("A decision needs approval to be switched on")
        return self


def paper() -> dict[str, Any]:
    return ScriptedPaper(ABSTRACT).search("")[0]


def run_demo(request: DemoRequest) -> dict[str, Any]:
    """Run the workflow once; raise ValueError if the visitor's decision is not acceptable."""
    first = f"# Report\n\n{request.draft.strip()}"
    replies = {
        "analysis": [{"content": f"Comparison: checks reduced errors by 41.5% ({DOI})."}],
        "writing": [{"content": first}, {"content": f"# Report\n\n{CORRECT}"}],
    }
    with tempfile.TemporaryDirectory() as folder:

        def runtime(model: ScriptedModel) -> Any:
            # Limits are fixed here, so that server settings cannot change the demo.
            return runtime_for(
                model,
                folder,
                ScriptedPaper(ABSTRACT),
                require_approval=False,
                max_retries=2,
                max_llm_requests_per_run=20,
                max_run_tokens=0,
                max_run_seconds=20,
                max_live_runs_per_hour=0,
            )

        current = runtime(ScriptedModel(replies, crash_on=WRITING_CALL if request.crash else None))
        try:
            state = current.run(REQUEST, "demo", require_approval=request.approval)
        except KeyboardInterrupt:  # Raised by the scripted model to stand for a closed program.
            current = runtime(ScriptedModel({"writing": replies["writing"]}))
            state = current.resume("demo")
        steps, total = _steps(Path(folder), state)
        if request.decision and state["status"] == "awaiting_approval":
            state = current.decide("demo", Decision(**request.decision.model_dump()))
            steps[-1]["outcome"] = "decided"
    sent_back = any(step["outcome"] == "sent_back" for step in steps)
    return {
        "status": state["status"],
        "steps": steps,
        "total_ms": total,
        "model_calls": len(state["llm_executions"]),
        "first_draft_published": not sent_back and first in _shown(state),
        "answer": state["final_response"],
        "pending_answer": state["pending_answer"],
        "error": state["error"],
    }


def _shown(state: WorkflowState) -> str:
    return state["final_response"] or state["pending_answer"]


def _lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _steps(folder: Path, state: WorkflowState) -> tuple[list[dict[str, Any]], float]:
    """Join the trace, which has the order and times, with what each agent wrote."""
    spans = sorted(_lines(folder / "demo.trace.jsonl"), key=lambda span: span["start"])
    written = [e for e in _lines(folder / "demo.recording.jsonl") if e["kind"] == "llm"]
    reviews = iter(state["reviewer_feedback"])
    begin = spans[0]["start"]
    steps = []
    for span in spans:
        if not span["name"].startswith("invoke_agent "):
            continue
        agent = span["name"].removeprefix("invoke_agent ")
        asked = any(
            other["parent_id"] == span["span_id"] and other["name"].startswith("chat")
            for other in spans
        )
        text, outcome = "", "done"
        if span["error"]:
            interrupted = span["error"] == "KeyboardInterrupt"
            outcome = "interrupted" if interrupted else "failed"
        elif agent == "reviewer":
            review = next(reviews)
            text = review.feedback
            outcome = "approved" if review.decision.value == "APPROVED" else "sent_back"
        elif asked:
            entry = next(item for item in written if item["agent_name"] == agent)
            written.remove(entry)
            text = _text(entry["content"])
        elif not steps or span is not spans[-1] and steps[-1]["outcome"] == "interrupted":
            outcome = "kept"  # A resumed run keeps its plan and finished steps.
        elif state["status"] == "awaiting_approval":
            outcome = "waiting"
        steps.append(
            {
                "agent": agent,
                "outcome": outcome,
                "checked_by": None if agent != "reviewer" else "model" if asked else "code",
                "text": text,
                "start_ms": round((span["start"] - begin) / 1e6, 1),
                "ms": round((span["end"] - span["start"]) / 1e6, 1),
            }
        )
    return steps, round((max(span["end"] for span in spans) - begin) / 1e6, 1)


def _text(content: Any) -> str:
    if isinstance(content, dict) and "subtasks" in content:
        return "\n".join(
            f"{number}. {task['description']} ({task['assigned_specialist']})"
            for number, task in enumerate(content["subtasks"], 1)
        )
    return content["content"] if isinstance(content, dict) else str(content)
