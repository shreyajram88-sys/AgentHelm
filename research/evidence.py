"""Combine and order retrieved records without inventing or silently losing any."""

import re
from typing import Any

_ABSTRACT_BOOST = 5
_MIN_QUERY_WORDS = 3
_MAX_QUERY_WORDS = 8


def _title_key(record: dict[str, Any]) -> str:
    return "".join(char for char in str(record.get("title") or "").casefold() if char.isalnum())


def _same_work(first: dict[str, Any], second: dict[str, Any]) -> bool:
    if str(first["doi"]).casefold() == str(second["doi"]).casefold():
        return True
    title = _title_key(first)
    return bool(title) and title == _title_key(second)


def merge_records(
    earlier: list[dict[str, Any]], new: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Add new records, dropping duplicates by DOI or title; a copy with an abstract wins."""
    merged = list(earlier)
    for record in new:
        match = next((i for i, item in enumerate(merged) if _same_work(item, record)), None)
        if match is None:
            merged.append(record)
        elif record.get("abstract") and not merged[match].get("abstract"):
            merged[match] = record
    return merged


def prefer_abstracts(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Move records with abstracts up, but only a few places, so weak matches stay behind.

    Records must arrive in relevance order.
    """
    ranked = sorted(
        enumerate(records),
        key=lambda item: item[0] + (0 if item[1].get("abstract") else _ABSTRACT_BOOST),
    )
    return [record for _, record in ranked]


def focused_query(text: str) -> str:
    """Keep one short topic: models often pack several comma-separated searches into one."""
    words: list[str] = []
    for phrase in re.split(r"[,;|\n]", text):
        words += phrase.split()
        if len(words) >= _MIN_QUERY_WORDS:
            break
    return " ".join(words[:_MAX_QUERY_WORDS])
