"""Combine and order retrieved records without inventing or silently losing any."""

import re
from typing import Any

_ABSTRACT_BOOST = 5
_MIN_QUERY_WORDS = 3
_MAX_QUERY_WORDS = 8
_MIN_TITLE_KEY = 20  # Shorter titles are too generic to recognise inside running text.


def _text_key(text: str) -> str:
    return "".join(char for char in text.casefold() if char.isalnum())


def _title_key(record: dict[str, Any]) -> str:
    return _text_key(str(record.get("title") or ""))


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


def select_records(
    records: list[dict[str, Any]], text: str, *, match_titles: bool = True
) -> list[dict[str, Any]]:
    """Return the records that ``text`` names by DOI or, if allowed, by full title."""
    plain = re.sub("[\u2010-\u2015]", "-", text)  # Models often write typographic hyphens.
    text_key = _text_key(text)

    def is_named(record: dict[str, Any]) -> bool:
        doi = re.escape(str(record.get("doi") or ""))
        if doi and re.search(doi + r"(?![-\w/]|[.;:(]\w)", plain, re.IGNORECASE):
            return True
        title = _title_key(record)
        return match_titles and len(title) >= _MIN_TITLE_KEY and title in text_key

    return [record for record in records if is_named(record)]


def selected_evidence(structured_data: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the retrieved records a research answer relies on, or all if none were named."""
    records = [r for r in structured_data.get("retrieved_evidence", []) if isinstance(r, dict)]
    selected = structured_data.get("selected_dois")
    return [r for r in records if r["doi"] in selected] if selected else records


def focused_query(text: str) -> str:
    """Keep one short topic: models often pack several comma-separated searches into one."""
    words: list[str] = []
    for phrase in re.split(r"[,;|\n]", text):
        words += phrase.split()
        if len(words) >= _MIN_QUERY_WORDS:
            break
    return " ".join(words[:_MAX_QUERY_WORDS])
