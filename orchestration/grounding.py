"""Deterministic citation check applied to the final answer."""

import re
from collections.abc import Iterable
from typing import Any

from orchestration.claims import (
    DOI,
    numbers_message,
    plain,
    unsupported_numbers,
    wording_problem,
)
from research.evidence import select_records

_STRONG = re.compile(
    r"\b(?:the (?:most|only|highest|strongest)|best|superior|outperform\w*|prove[sn]?|always|never"
    r"|guarantee\w*|eliminat\w*)\b",
    re.IGNORECASE,
)
_MAX_CLAIMS = 5
_MAX_CLAIM_CHARS = 160
_DOI_URL = re.compile(r"^https?://(?:dx\.)?doi\.org/", re.IGNORECASE)


def unsupported_dois(text: str, sources: Iterable[str], user_request: str) -> list[str]:
    """Return DOIs in ``text`` that were neither retrieved nor supplied by the user.

    This proves only that a cited record was retrieved, not that it supports the claim.
    """
    allowed = {_DOI_URL.sub("", source) for source in sources if _DOI_URL.match(source)}
    allowed.update(match.rstrip(".,;:!?)*_'") for match in DOI.findall(user_request))
    remaining = plain(text)
    # Remove known DOIs first: real ones may contain brackets that no simple pattern can parse.
    for doi in sorted(allowed, key=len, reverse=True):
        remaining = re.sub(
            re.escape(plain(doi)) + r"(?![-\w/]|[.;:(]\w)", " ", remaining, flags=re.IGNORECASE
        )
    return [doi.rstrip(".,;:!?)*_'") for doi in DOI.findall(remaining)]


def _word_stems(text: str) -> list[str]:
    return [word[:6] for word in re.findall(r"[a-z]{5,}", plain(text).casefold())]


def claims_to_check(text: str, papers: list[dict[str, Any]]) -> list[str]:
    """Point a reviewer to sentences with strong wording or details the abstracts lack.

    Only a hint: it compares words, not meaning, so it both misses and over-reports claims.
    """
    known_text = " ".join(f"{p.get('title') or ''} {p.get('abstract') or ''}" for p in papers)
    known = set(_word_stems(known_text))
    scored = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", DOI.sub("", text)):
        sentence = sentence.strip(" -*>|\t")
        if sentence.startswith("#") or sentence.casefold().startswith("our assessment"):
            continue
        stems = _word_stems(sentence)
        new = [stem for stem in stems if stem not in known]
        strong = any(
            m[0].casefold() not in known_text.casefold() for m in _STRONG.finditer(sentence)
        )
        if strong or (len(new) >= 3 and len(new) * 2 >= len(stems)):
            scored.append((not strong, -len(new) / max(len(stems), 1), sentence))
    scored.sort(key=lambda item: item[:2])
    return [
        s if len(s) <= _MAX_CLAIM_CHARS else s[:_MAX_CLAIM_CHARS] + " [truncated]"
        for *_, s in scored[:_MAX_CLAIMS]
    ]


def citation_problem(
    text: str,
    sources: Iterable[str],
    user_request: str,
    papers: list[dict[str, Any]],
    *,
    check_wording: bool = True,
) -> tuple[str, str] | None:
    """Return the error category and message for a badly cited answer, or None if it is fine."""
    if unsupported_dois(text, sources, user_request):
        return "ungrounded_citation", "The final answer cited a DOI that was not retrieved."
    if papers and not DOI.search(plain(text)):
        return "uncited_answer", "The final answer did not cite any of the retrieved papers."
    if papers and (numbers := unsupported_numbers(text, papers, user_request)):
        return "unsupported_number", numbers_message(numbers)
    if papers and check_wording and (problem := wording_problem(text, papers)):
        return "misstated_finding", problem
    return None


def with_references(text: str, papers: list[dict[str, Any]]) -> str:
    """Append a reference list built only from retrieved records that the text cites."""
    lines = []
    for paper in select_records(papers, plain(text), match_titles=False):
        authors = paper.get("authors") or ["Authors not listed"]
        names = ", ".join(authors[:3]) + (" et al." if len(authors) > 3 else "")
        note = "" if paper.get("abstract") else " (title only; findings unknown)"
        lines.append(
            f"- {names} ({paper.get('published') or 'date unavailable'}). "
            f"{str(paper['title']).rstrip('.')}. {paper['url']}{note}"
        )
    return f"{text.rstrip()}\n\n## References\n" + "\n".join(lines) if lines else text
