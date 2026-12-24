"""Deterministic citation check applied to the final answer."""

import html
import re
from collections.abc import Iterable
from urllib.parse import unquote

_DOI = re.compile(r"\b10\.\d{4,9}/[^\s\"<>\[\]]+", re.IGNORECASE)
_DOI_URL = re.compile(r"^https?://(?:dx\.)?doi\.org/", re.IGNORECASE)


def unsupported_dois(text: str, sources: Iterable[str], user_request: str) -> list[str]:
    """Return DOIs in ``text`` that were neither retrieved nor supplied by the user.

    This proves only that a cited record was retrieved, not that it supports the claim.
    """
    allowed = {_DOI_URL.sub("", source) for source in sources if _DOI_URL.match(source)}
    allowed.update(match.rstrip(".,;:!?)*_'") for match in _DOI.findall(user_request))
    remaining = html.unescape(unquote(text))
    # Remove known DOIs first: real ones may contain brackets that no simple pattern can parse.
    for doi in sorted(allowed, key=len, reverse=True):
        remaining = re.sub(
            re.escape(doi) + r"(?![-\w/]|[.;:(]\w)", " ", remaining, flags=re.IGNORECASE
        )
    return _DOI.findall(remaining)
