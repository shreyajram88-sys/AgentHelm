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


def search_returning(items, limit):
    body = BytesIO(json.dumps({"message": {"items": items}}).encode())
    with patch("research.crossref.urlopen", return_value=body) as opened:
        records = CrossrefResearchProvider().search("test research", limit=limit)
    return [record["doi"] for record in records], opened.call_args.args[0].full_url


def work(name, abstract=None, title=None):
    return {"DOI": f"10.1000/{name}", "title": [title or name], "abstract": abstract}


def test_records_with_abstracts_come_first_in_relevance_order():
    items = [work("a"), work("b", "Text."), work("c"), work("d", "Text."), work("e", "Text.")]
    assert search_returning(items, 4)[0] == ["10.1000/b", "10.1000/d", "10.1000/e", "10.1000/a"]


def test_records_without_abstracts_are_still_returned_when_that_is_all_there_is():
    assert search_returning([work("a"), work("b")], 5)[0] == ["10.1000/a", "10.1000/b"]


def test_search_considers_more_candidates_than_it_returns():
    dois, url = search_returning([work(str(i)) for i in range(20)], 5)
    assert len(dois) == 5
    assert "rows=20" in url


def test_duplicate_records_in_one_search_are_removed():
    items = [work("a", title="Same Title"), work("b", title="Same title."), work("c")]
    assert search_returning(items, 5)[0] == ["10.1000/a", "10.1000/c"]


def test_an_abstract_does_not_lift_a_weak_match_over_the_best_ones():
    items = [work(f"best{i}") for i in range(5)] + [work(f"mid{i}") for i in range(5)]
    items += [work(f"weak{i}", "Text.") for i in range(10)]
    assert search_returning(items, 5)[0] == [f"10.1000/best{i}" for i in range(5)]


def test_the_best_match_is_returned_even_without_an_abstract():
    items = [work("best")] + [work(f"other{i}", "Text.") for i in range(19)]
    dois = search_returning(items, 5)[0]
    assert len(dois) == 5
    assert "10.1000/best" in dois
