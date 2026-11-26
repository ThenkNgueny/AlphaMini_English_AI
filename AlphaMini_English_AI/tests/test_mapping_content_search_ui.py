"""Search-by-content Mapping is read-only, source-grounded, and easy to use."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from src.web import mapping_content_search as search
from src.web import routes_pages


def _fake_index():
    books = {
        "urn:alphamini:kb-v3:source:" + "a" * 64:
            [SimpleNamespace(grade=3, volume=1)],
        "urn:alphamini:kb-v3:source:" + "b" * 64:
            [SimpleNamespace(grade=5, volume=1)],
    }
    return SimpleNamespace(dataset_books=books)


def test_search_filters_real_scoped_graphs_and_parses_provenance(monkeypatch):
    queries = []

    class Client:
        def __init__(self, **kwargs):
            assert kwargs["endpoint"] == "http://127.0.0.1:3030"
            assert kwargs["dataset"] == search.PRODUCTION_DATASET

        def query(self, sparql):
            queries.append(sparql)
            return {"results": {"bindings": [{
                "g": {"value": "urn:alphamini:kb-v3:source:" + "b" * 64},
                "text": {"value": "My future job"},
                "type": {"value": "heading"},
                "pageNum": {"value": "36"},
                "blockId": {"value": "test-source-block"},
            }]}}

    monkeypatch.setattr(search, "build_collections", lambda: {})
    monkeypatch.setattr(search, "build_v3_graph_index", lambda _: _fake_index())
    monkeypatch.setattr(search, "FusekiClient", Client)
    result = search.search_source_content("future", grade=5, volume=1, limit=10)
    assert result["count"] == 1 and result["read_only"] is True
    assert result["results"][0]["grade"] == 5
    assert result["results"][0]["volume"] == 1
    assert result["results"][0]["page"] == 36
    assert result["results"][0]["text"] == "My future job"
    assert "urn:alphamini:kb-v3:source:" + "b" * 64 in queries[0]
    assert "urn:alphamini:kb-v3:source:" + "a" * 64 not in queries[0]
    assert "SELECT DISTINCT" in queries[0] and "LIMIT 10" in queries[0]
    assert not any(key in queries[0] for key in ("INSERT DATA", "DROP GRAPH", "DELETE WHERE"))


def test_keyword_escaped_and_unsupported_filters_rejected(monkeypatch):
    assert search._literal('example" } ; DROP ALL #') == '"example\\" } ; DROP ALL #"'
    monkeypatch.setattr(search, "build_collections", lambda: {})
    monkeypatch.setattr(search, "build_v3_graph_index", lambda _: _fake_index())
    for kwargs in (
        {"query": "a"},
        {"query": "test", "grade": 13},  # Grades 1-12 are valid; reject out-of-range.
        {"query": "test", "volume": 3},
        {"query": "test", "kind": "random-uri"},
        {"query": "test", "limit": 0},
        {"query": "test", "limit": 1000},
    ):
        with pytest.raises(HTTPException) as error:
            search.search_source_content(**kwargs)
        assert error.value.status_code == 422


def test_grade_volume_with_no_registered_pdf_returns_empty(monkeypatch):
    monkeypatch.setattr(search, "build_collections", lambda: {})
    monkeypatch.setattr(search, "build_v3_graph_index", lambda _: _fake_index())
    result = search.search_source_content("school", grade=4, volume=2)
    assert result["results"] == [] and result["count"] == 0


def test_mapping_is_simple_first_and_preserves_rdf_advanced():
    html = routes_pages.page_mapping().body.decode("utf-8")
    assert 'id="contentSearchForm"' in html
    assert 'id="contentSearchInput"' in html
    assert 'id="contentGrade"' in html
    assert 'id="contentVolume"' in html
    assert 'id="contentKind"' in html
    assert 'id="contentResults"' in html
    assert 'id="mappingAdvanced"' in html
    assert 'id="mapForm"' in html
    assert html.index('id="contentSearchForm"') < html.index('id="mappingAdvanced"')
    assert "Entity ID, URI (nâng cao)" in html


def test_long_history_css_has_bounded_scroll_and_pinned_composer():
    from pathlib import Path
    css = (Path(__file__).resolve().parents[1] /
           "src/web/static/css/workbench-v4.css").read_text(encoding="utf8")
    assert ".workbench-layout:has(.ai-chat-shell)" in css
    assert ".workbench-main:has(.ai-chat-shell)" in css
    assert ".workbench-content.container .ai-chat-thread" in css
    assert "flex:1 1 0;min-height:0;overflow-y:auto" in css
    assert ".workbench-content.container .ai-chat-bottom" in css
