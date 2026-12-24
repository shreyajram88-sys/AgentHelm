"""Research retrieval provider contracts."""

from typing import Any, Protocol

RESULTS_PER_SEARCH = 5


class ResearchProvider(Protocol):
    """Search external sources and return verifiable metadata and evidence."""

    name: str

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        """Return source records containing metadata and retrieved text."""
