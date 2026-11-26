"""Dataset picker shows real exact Fuseki triple counts without repeated scans."""
from __future__ import annotations

from src.web import fuseki_selection as picker


def test_actual_count_is_cached_and_refresh_bypasses_cache(monkeypatch):
    calls = []
    class FakeClient:
        def __init__(self, *, endpoint, dataset, timeout, max_attempts):
            assert endpoint == picker.FUSEKI_URL and max_attempts == 1
            calls.append((dataset, timeout))
        def query(self, query):
            assert query == picker._COUNT_QUERY
            return {"results": {"bindings": [{"n": {"value": "1986373"}}]}}
    monkeypatch.setattr(picker, "FusekiClient", FakeClient)
    monkeypatch.setattr(picker, "_triple_count_cache", {})
    assert picker._exact_triple_count("AlphaminiEnglishAi") == 1_986_373
    assert picker._exact_triple_count("AlphaminiEnglishAi") == 1_986_373
    assert len(calls) == 1
    assert picker._exact_triple_count("AlphaminiEnglishAi", refresh=True) == 1_986_373
    assert len(calls) == 2


def test_count_timeout_never_fabricates_zero_or_marks_valid_dataset_offline(monkeypatch):
    class BrokenClient:
        def __init__(self, **kwargs):
            pass
        def query(self, query):
            raise TimeoutError("Counting is slow")
    monkeypatch.setattr(picker, "FusekiClient", BrokenClient)
    monkeypatch.setattr(picker, "_triple_count_cache", {})
    monkeypatch.setattr(picker, "list_registered_datasets", lambda **kwargs: ["AlphaminiEnglishAi"])
    monkeypatch.setattr(picker, "inspect_dataset", lambda name: picker.DatasetInfo(
        name=name, graph_uris=("urn:some:graph",), triples=None, has_data=True,
    ))
    descriptions = picker.list_dataset_descriptions()
    assert descriptions[0]["connected"] is True
    assert descriptions[0]["triples"] is None
    assert descriptions[0]["qa_mode"] == "v3-read-only" if descriptions[0]["source_graphs"] else descriptions[0]["qa_mode"] == "rdf-read-only"


def test_empty_dataset_shows_true_zero_without_count_query(monkeypatch):
    monkeypatch.setattr(picker, "list_registered_datasets", lambda **kwargs: ["Test"])
    monkeypatch.setattr(picker, "inspect_dataset", lambda name: picker.DatasetInfo(name, (), None, has_data=False))
    monkeypatch.setattr(picker, "_exact_triple_count", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("Should not count empty")))
    assert picker.list_dataset_descriptions()[0]["triples"] == 0
