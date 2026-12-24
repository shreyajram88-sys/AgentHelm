"""Combine and order retrieved records without inventing or silently losing any."""

from typing import Any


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


def abstracts_first(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Move records with abstracts to the front, otherwise keeping relevance order."""
    return sorted(records, key=lambda record: not record.get("abstract"))
