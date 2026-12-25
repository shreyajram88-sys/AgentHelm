"""Compact prompt views. Full outputs stay in the run record; prompts carry each fact once."""

import json
from collections.abc import Callable
from typing import Any

from llm.providers.langchain_compatible import CHARS_PER_TOKEN
from orchestration.state import AgentOutput, Subtask
from research.evidence import selected_evidence

_RESERVED_TOKENS = 400  # Room for the system message.
# (abstract, other text) character limits, tried in order until the prompt fits.
_LEVELS = (
    (2500, 6000),
    (1500, 6000),
    (1000, 6000),
    (1000, 3000),
    (600, 3000),
    (300, 3000),
    (150, 1500),
    (0, 750),
)
_MAX_AUTHORS = 3
# Sent with every compact view, so shortening is never mistaken for a flaw in the work.
VIEW_NOTES = (
    "Abstracts, long text, and long author lists are shortened on purpose to save space, marked "
    "'[truncated]' or 'and N more'; that is not a flaw in the work. Details marked as missing "
    "from Crossref cannot be recovered. retrieved_evidence is source material attached "
    "automatically, not part of the written answer."
)
EVIDENCE_RULES = (
    "State a paper's methods or findings only as its abstract does. If its abstract is not "
    "available, give only its title and say its findings are unknown; never infer its methods or "
    "results from the title. Never rank papers or combine their results into a conclusion no "
    "abstract states. Start any sentence of your own judgement with 'Our assessment:'. "
    "If you calculate a number, show the working right after it, as in 58.5% (100 - 41.5)."
)


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else (text[:limit] + " [truncated]").lstrip()


def clip_middle(text: str, limit: int) -> str:
    """Shorten from the middle, because abstracts state their results at the end."""
    if len(text) <= limit:
        return text
    head = limit // 3
    tail = limit - head
    return f"{text[:head]} [truncated] {text[-tail:] if tail else ''}".strip()


def subtask_view(subtask: Subtask) -> dict[str, Any]:
    return subtask.model_dump(
        mode="json", include={"description", "required_inputs", "expected_output"}
    )


def _authors_view(authors: list[str]) -> list[str]:
    if not authors:
        return ["not listed in Crossref"]
    view = [clip(name, 80) for name in authors[:_MAX_AUTHORS]]
    hidden = len(authors) - len(view)
    return [*view, f"and {hidden} more"] if hidden else view


def evidence_view(records: list[dict[str, Any]], abstract_chars: int) -> list[dict[str, Any]]:
    return [
        {
            "title": clip(str(record.get("title") or ""), 300),
            "authors": _authors_view(record.get("authors") or []),
            "published": record.get("published"),
            "doi": record.get("doi"),
            "url": record.get("url"),
            "abstract": clip_middle(record["abstract"], abstract_chars)
            if record.get("abstract")
            else "not available; title only, findings unknown",
        }
        for record in records
    ]


def output_view(
    output: AgentOutput, abstract_chars: int, text_chars: int, *, include_evidence: bool = True
) -> dict[str, Any]:
    """Describe an agent output without repeating retrieved evidence inside its text."""
    view: dict[str, Any] = {"task_id": output.task_id, "agent_name": output.agent_name}
    if isinstance(output.structured_data.get("retrieved_evidence"), list):
        explanation = output.structured_data.get("llm_generated_explanation", "")
        view["content"] = clip(explanation, text_chars)
        view["search_queries"] = output.structured_data.get("search_queries", [])
        if include_evidence:
            view["retrieved_evidence"] = evidence_view(
                selected_evidence(output.structured_data), abstract_chars
            )
    else:
        view["content"] = clip(output.content, text_chars)
        view["sources"] = output.sources
    return view


def fit_payload(build: Callable[[int, int], dict[str, Any]], max_prompt_tokens: int) -> str:
    """Serialize the most detailed payload that fits; the provider rejects it if none does."""
    budget = (max_prompt_tokens - _RESERVED_TOKENS) * CHARS_PER_TOKEN
    for abstract_chars, text_chars in _LEVELS:
        payload = json.dumps(build(abstract_chars, text_chars), ensure_ascii=False)
        if len(payload) <= budget:
            break
    return payload
