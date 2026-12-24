"""Compact prompt views. Full outputs stay in the run record; prompts carry each fact once."""

import json
from collections.abc import Callable
from typing import Any

from llm.providers.langchain_compatible import CHARS_PER_TOKEN
from orchestration.state import AgentOutput, Subtask

_RESERVED_TOKENS = 400  # Room for the system message.
# (abstract, other text) character limits, tried in order until the prompt fits.
_LEVELS = ((600, 6000), (300, 3000), (150, 1500), (0, 750))


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + " [truncated]"


def subtask_view(subtask: Subtask) -> dict[str, Any]:
    return subtask.model_dump(
        mode="json", include={"description", "required_inputs", "expected_output"}
    )


def evidence_view(records: list[dict[str, Any]], abstract_chars: int) -> list[dict[str, Any]]:
    view = []
    for record in records:
        item = {
            "title": clip(str(record.get("title") or ""), 300),
            "published": record.get("published"),
            "doi": record.get("doi"),
            "url": record.get("url"),
        }
        if abstract_chars and record.get("abstract"):
            item["abstract"] = clip(record["abstract"], abstract_chars)
        view.append(item)
    return view


def output_view(
    output: AgentOutput, abstract_chars: int, text_chars: int, *, include_evidence: bool = True
) -> dict[str, Any]:
    """Describe an agent output without repeating retrieved evidence inside its text."""
    view: dict[str, Any] = {"task_id": output.task_id, "agent_name": output.agent_name}
    records = output.structured_data.get("retrieved_evidence")
    if isinstance(records, list):
        explanation = output.structured_data.get("llm_generated_explanation", "")
        view["content"] = clip(explanation, text_chars)
        view["search_queries"] = output.structured_data.get("search_queries", [])
        if include_evidence:
            view["retrieved_evidence"] = evidence_view(records, abstract_chars)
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
