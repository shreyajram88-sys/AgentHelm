"""Crossref scholarly metadata search using its public REST API."""

import html
import json
import re
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from research.base import RESULTS_PER_SEARCH
from research.evidence import merge_records, prefer_abstracts

CANDIDATES_PER_SEARCH = 20
# Told to the planner so it only asks for work this search can support.
SEARCH_LIMITS = (
    f"Research runs a keyword search of Crossref and gets up to {RESULTS_PER_SEARCH} records per "
    "search: title, authors, date, DOI, and only sometimes an abstract. It has no full text or "
    "web access, and it cannot filter by date, venue, or study type."
)


class ResearchRetrievalError(RuntimeError):
    """A safe, user-facing retrieval failure without response body details."""


class CrossrefResearchProvider:
    """Retrieve deposited scholarly work metadata and abstracts from Crossref."""

    name = "crossref"
    endpoint = "https://api.crossref.org/works"

    def __init__(self, *, timeout_seconds: float = 12.0, mailto: str | None = None) -> None:
        self.timeout_seconds = timeout_seconds
        self.mailto = mailto

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        clean_query = query.strip()
        if not clean_query:
            raise ValueError("Research query cannot be empty")
        # Fetch extra candidates, because many deposited records have no abstract.
        params = {"query.bibliographic": clean_query, "rows": CANDIDATES_PER_SEARCH}
        if self.mailto:
            params["mailto"] = self.mailto
        request = Request(
            f"{self.endpoint}?{urlencode(params)}",
            headers={
                "Accept": "application/json",
                "User-Agent": "AgentHelm/0.2 (research retrieval)",
            },
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            raise ResearchRetrievalError(
                f"Crossref research retrieval failed (HTTP {exc.code}). Try again later."
            ) from None
        except (
            URLError,
            TimeoutError,
            OSError,
            UnicodeDecodeError,
            json.JSONDecodeError,
        ):
            raise ResearchRetrievalError(
                "Crossref research retrieval failed. Check connectivity and try again."
            ) from None
        try:
            items = payload["message"]["items"]
            if not isinstance(items, list):
                raise TypeError
            records = [record for item in items if (record := self._record(item)) is not None]
        except (KeyError, TypeError):
            raise ResearchRetrievalError(
                "Crossref returned an invalid research response. No evidence was accepted."
            ) from None
        return prefer_abstracts(merge_records([], records))[: max(1, min(limit, 10))]

    @staticmethod
    def _record(item: Any) -> dict[str, Any] | None:
        if not isinstance(item, dict):
            return None
        doi = item.get("DOI")
        title = item.get("title")
        if not isinstance(doi, str) or not doi.strip() or not isinstance(title, list) or not title:
            return None
        title_text = str(title[0]).strip()
        if not title_text:
            return None
        authors = []
        for author in item.get("author") or []:
            if isinstance(author, dict):
                name = " ".join(
                    part for part in (author.get("given"), author.get("family")) if part
                )
                if name:
                    authors.append(name[:200])
        published = None
        for field in ("published-print", "published-online", "created"):
            date_value = item.get(field)
            date_parts = date_value.get("date-parts") if isinstance(date_value, dict) else None
            if date_parts and date_parts[0] and date_parts[0][0] is not None:
                published = "-".join(str(part) for part in date_parts[0])
                break
        abstract = item.get("abstract")
        abstract_text = None
        if isinstance(abstract, str) and abstract.strip():
            abstract_text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", abstract)))
            abstract_text = abstract_text.strip()[:5000] or None
        doi = doi.strip()
        return {
            "provider": "crossref",
            "doi": doi,
            "title": title_text[:1000],
            "authors": authors[:20],
            "publisher": str(item.get("publisher", ""))[:300] or None,
            "published": published,
            "type": str(item.get("type", ""))[:100] or None,
            "url": f"https://doi.org/{doi}",
            "crossref_record_url": f"https://api.crossref.org/works/{doi}",
            "abstract": abstract_text,
        }
