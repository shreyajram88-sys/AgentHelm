"""Factory for independently configured external research providers."""

from typing import Any

from research.base import ResearchProvider
from research.crossref import CrossrefResearchProvider


def create_research_provider(settings: Any) -> ResearchProvider:
    if settings.research_provider == "crossref":
        return CrossrefResearchProvider(
            timeout_seconds=settings.research_timeout_seconds,
            mailto=settings.crossref_mailto or None,
        )
    raise ValueError("Unsupported research retrieval provider")
