import json
from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError

import pytest

from research.crossref import CrossrefResearchProvider, ResearchRetrievalError


def test_crossref_maps_actual_response_and_preserves_source_metadata():
    payload = {
        "message": {
            "items": [
                {
                    "DOI": "10.1000/example",
                    "title": ["A research title"],
                    "author": [{"given": "Ada", "family": "Lovelace"}],
                    "publisher": "Example Press",
                    "published-print": {"date-parts": [[2024, 3]]},
                    "type": "journal-article",
                    "abstract": "<jats:p>Evidence &amp; results.</jats:p>",
                }
            ]
        }
    }

    class Response(BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()

    with patch("research.crossref.urlopen", return_value=Response(json.dumps(payload).encode())):
        result = CrossrefResearchProvider().search("test research", limit=2)

    assert len(result) == 1
    assert result[0]["doi"] == "10.1000/example"
    assert result[0]["url"] == "https://doi.org/10.1000/example"
    assert result[0]["authors"] == ["Ada Lovelace"]
    assert result[0]["abstract"] == "Evidence & results."


def test_crossref_failure_is_clear_and_does_not_return_mock_evidence():
    with patch("research.crossref.urlopen", side_effect=OSError("private transport detail")):
        with pytest.raises(ResearchRetrievalError, match="Crossref research retrieval failed"):
            CrossrefResearchProvider().search("test research")


def test_crossref_rejects_empty_query_without_network():
    provider = CrossrefResearchProvider()
    with pytest.raises(ValueError, match="cannot be empty"):
        provider.search("  ")


def test_crossref_http_failure_reports_only_the_status():
    error = HTTPError("https://private.example", 429, "private reason", None, None)
    with patch("research.crossref.urlopen", side_effect=error):
        with pytest.raises(ResearchRetrievalError, match=r"failed \(HTTP 429\)") as raised:
            CrossrefResearchProvider().search("test research")
    assert "private" not in str(raised.value)
