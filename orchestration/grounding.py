"""Deterministic citation check applied to the final answer."""

import html
import re
from collections.abc import Iterable
from typing import Any
from urllib.parse import unquote

from research.evidence import select_records

_DOI = re.compile(r"\b10\.\d{4,9}/[^\s\"<>\[\]]+", re.IGNORECASE)
_DOI_URL = re.compile(r"^https?://(?:dx\.)?doi\.org/", re.IGNORECASE)



def _plain(text: str) -> str:
    """Undo encodings and typographic hyphens that would hide a real DOI."""
    return re.sub("[\u2010-\u2015]", "-", html.unescape(unquote(text)))


def unsupported_dois(text: str, sources: Iterable[str], user_request: str) -> list[str]:
    """Return DOIs in ``text`` that were neither retrieved nor supplied by the user.

    This proves only that a cited record was retrieved, not that it supports the claim.
    """
    allowed = {_DOI_URL.sub("", source) for source in sources if _DOI_URL.match(source)}
    allowed.update(match.rstrip(".,;:!?)*_'") for match in _DOI.findall(user_request))
    remaining = _plain(text)
    # Remove known DOIs first: real ones may contain brackets that no simple pattern can parse.
    for doi in sorted(allowed, key=len, reverse=True):
        remaining = re.sub(
            re.escape(_plain(doi)) + r"(?![-\w/]|[.;:(]\w)", " ", remaining, flags=re.IGNORECASE
        )
    return _DOI.findall(remaining)


def citation_problem(
    text: str, sources: Iterable[str], user_request: str, papers: list[dict[str, Any]]
) -> tuple[str, str] | None:
    """Return the error category and message for a badly cited answer, or None if it is fine."""
    if unsupported_dois(text, sources, user_request):
        return "ungrounded_citation", "The final answer cited a DOI that was not retrieved."
    if papers and not _DOI.search(_plain(text)):
        return "uncited_answer", "The final answer did not cite any of the retrieved papers."
    return None


def with_references(text: str, papers: list[dict[str, Any]]) -> str:
    """Append a reference list built only from retrieved records that the text cites."""
    lines = []
    for paper in select_records(papers, _plain(text), match_titles=False):
        authors = paper.get("authors") or ["Authors not listed"]
        names = ", ".join(authors[:3]) + (" et al." if len(authors) > 3 else "")
        note = "" if paper.get("abstract") else " (title only; findings unknown)"
        lines.append(
            f"- {names} ({paper.get('published') or 'date unavailable'}). "
            f"{str(paper['title']).rstrip('.')}. {paper['url']}{note}"
        )
    return f"{text.rstrip()}\n\n## References\n" + "\n".join(lines) if lines else text
