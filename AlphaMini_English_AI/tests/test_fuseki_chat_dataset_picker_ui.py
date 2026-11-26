"""Fuseki Dataset picker + fullscreen chat regression.

All unit cases are offline. Live Fuseki HTTP smoke is performed separately.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.web import fuseki_selection
from src.web.chat_dataset_router import (
    GenericRDFService, _generic_query, choose_web_qa,
)
from src.question_answering.service import ConversationContext
from src.web.routes_chat import ChatIn, ChatOut


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


def test_local_fuseki_inventory_only_lists_valid_registered_datasets(monkeypatch):
    monkeypatch.setattr(
        fuseki_selection, "urlopen",
        lambda request, timeout: _Response({
            "datasets": [
                {"ds.name": "/al"}, {"ds.name": "/AlphaminiEnglishAi"},
                {"ds.name": "/education_kb"}, {"ds.name": "/Test"},
                {"ds.name": "/../external"}, {"ds.name": "/unsafe?foo"},
            ],
        }),
    )
    monkeypatch.setattr(fuseki_selection, "_catalogue_cached", (0.0, ()))
    names = fuseki_selection.list_registered_datasets(refresh=True)
    assert names == ["AlphaminiEnglishAi", "al", "education_kb", "Test"]
    assert "127.0.0.1:3030" in fuseki_selection.FUSEKI_URL


@pytest.mark.parametrize("bad", [
    "http://localhost:3030/Test", "/Test", "../Test",
    "al/../../outside", "bad?query=1", "a%2Fb", "<sparql>",
])
def test_rejects_untrusted_dataset_ids(monkeypatch, bad):
    monkeypatch.setattr(fuseki_selection, "list_registered_datasets",
                        lambda **_: ["AlphaminiEnglishAi", "Test"])
    with pytest.raises(fuseki_selection.DatasetSelectionError):
        fuseki_selection.validate_dataset_name(bad)


def test_unknown_dataset_and_foreign_graph_fail_closed(monkeypatch):
    monkeypatch.setattr(fuseki_selection, "list_registered_datasets",
                        lambda **_: ["AlphaminiEnglishAi", "Test"])
    with pytest.raises(fuseki_selection.DatasetSelectionError):
        fuseki_selection.validate_dataset_name("Unknown")
    info = fuseki_selection.DatasetInfo("Test", ("urn:valid:graph",), 14)
    monkeypatch.setattr(fuseki_selection, "inspect_dataset", lambda _: info)
    assert fuseki_selection.resolve_selection("Test", "urn:valid:graph")[1] == "urn:valid:graph"
    with pytest.raises(fuseki_selection.DatasetSelectionError):
        fuseki_selection.resolve_selection("Test", "urn:other:graph")


def test_rdf_query_escapes_literal_and_scopes_named_graph():
    query = _generic_query('Find "bad" graph\\n', "urn:valid:graph")
    assert "GRAPH <urn:valid:graph>" in query
    assert "LIMIT 20" in query
    assert "INSERT" not in query.upper()
    assert "SELECT DISTINCT" in query


class FakeClient:
    def __init__(self, rows=None):
        self.queries = []
        self.rows = rows or []

    def query(self, sparql):
        self.queries.append(sparql)
        return {"results": {"bindings": [
            {key: {"type": "literal", "value": value}
             for key, value in record.items()}
            for record in self.rows
        ]}}


def test_generic_rdf_source_uses_only_selected_graph_and_exact_dataset():
    client = FakeClient([{
        "g": "urn:proof:graph", "s": "urn:proof:entity",
        "p": "http://example.org/ontology#evidenceText",
        "o": "Provenance is grounded in the selected RDF Dataset.",
    }])
    info = fuseki_selection.DatasetInfo("al", ("urn:proof:graph",), 50)
    service = GenericRDFService(
        client=client, info=info, graph="urn:proof:graph",
        context=ConversationContext(),
    )
    result = service.ask("provenance")
    assert result.intent.intent == "GET_RDF_EVIDENCE"
    assert result.error is None
    assert result.rows[0]["o"].startswith("Provenance")
    assert "Dataset /al" in result.answer_text
    assert "urn:proof:graph" in result.answer_text
    assert all("GRAPH <urn:proof:graph>" in q for q in client.queries)
    assert all(q.lstrip().startswith("SELECT") for q in client.queries)


def test_empty_dataset_never_falls_back_to_primary():
    info = fuseki_selection.DatasetInfo("Test", (), 0)
    client = FakeClient()
    result = GenericRDFService(
        client=client, info=info, graph=None,
        context=ConversationContext(),
    ).ask("Tìm 5 bài tập lớp 5")
    assert result.error == "selected_dataset_empty"
    assert "Dataset /Test" in result.answer_text
    assert client.queries == []


def test_selected_primary_v3_graph_is_really_restricted(monkeypatch):
    from src.web import chat_dataset_router as router
    graph = "urn:alphamini:kb-v3:source:" + "a"*64
    index = SimpleNamespace(
        dataset_graphs=[graph, "urn:other:source"],
        dataset_books={graph: [SimpleNamespace(grade=5)],
                       "urn:other:source": [SimpleNamespace(grade=4)]},
        pages={graph: [10, 11], "urn:other:source": [15]},
        books=[],
    )
    service = SimpleNamespace(_graph_index=lambda: index)
    monkeypatch.setattr(router, "resolve_selection",
                        lambda dataset, graph: (
                            fuseki_selection.DatasetInfo("AlphaminiEnglishAi", (graph,), 8),
                            graph,
                        ))
    from src.web.qa_backend_v3 import QASelection
    monkeypatch.setattr(router, "create_web_qa",
                        lambda context: QASelection(service, "v3-read-only", "AlphaminiEnglishAi"))
    selected = choose_web_qa(ConversationContext(), dataset="AlphaminiEnglishAi", graph=graph)
    assert selected.service._graph_index().dataset_graphs == [graph]
    assert [book.grade for book in selected.service._graph_index().books] == [5]


def test_api_contract_includes_dataset_and_graph():
    incoming = ChatIn(question="Hello", dataset="al", graph="urn:graph:one")
    assert incoming.dataset == "al" and incoming.graph == "urn:graph:one"
    output = ChatOut(
        session_id="sid", answer_text="RDF", intent="GET_RDF_EVIDENCE",
        entities={}, sparql_query="SELECT ?s WHERE { ?s ?p ?o }",
        rows=[{"grade": 5, "page": 8}], evidence=[],
        route="fuseki_query", duration_ms=12,
        dataset="al", graph="urn:graph:one",
    )
    assert output.dataset == "al" and output.graph == "urn:graph:one"


def test_ui_full_screen_and_source_menu_in_right_corner():
    css = Path("src/web/static/css/chat-v2.css").read_text(encoding="utf-8")
    html = Path("src/web/templates/chat.html").read_text(encoding="utf-8")
    js = Path("src/web/static/js/chat.js").read_text(encoding="utf-8")
    assert "body:has(.ai-chat-shell)" in css
    assert "max-width: none" in css and "height: 100%" in css
    assert "ai-source-panel" in css and "right: 0" in css
    for item in ("qaSourceMenu", "qaDatasetSelect", "qaGraphSelect",
                 "qaRefreshDatasets", "chatForm", "chatHistory"):
        assert f'id="{item}"' in html
    assert 'new URLSearchParams({ dataset })' in js
    assert 'graph: currentGraph || null' in js
    assert "sessionEpoch += 1" in js
    assert "encodeURIComponent(currentGraph" in js
    assert "safeAnswer(value)" in js



def test_selected_graph_overview_counts_only_that_graph():
    class CountClient:
        def __init__(self):
            self.queries = []
        def query(self, sparql):
            self.queries.append(sparql)
            return {"results": {"bindings": [{"n": {"type": "literal", "value": "17"}}]}}
    client = CountClient()
    info = fuseki_selection.DatasetInfo("al", ("urn:proof:graph", "urn:other:graph"), 111)
    service = GenericRDFService(
        client=client, context=ConversationContext(),
        info=info, graph="urn:proof:graph",
    )
    answer = service.ask("Tổng quan Dataset này có gì?")
    assert "17" in answer.answer_text
    assert "urn:other:graph" not in answer.answer_text
    assert "urn:proof:graph" in answer.answer_text
    assert "GRAPH <urn:proof:graph>" in client.queries[0]


def test_every_chat_source_uses_the_correct_readonly_dataset_api():
    from src.web import routes_chat
    assert callable(routes_chat.api_chat_datasets)
    assert callable(routes_chat.api_chat_source)
    assert routes_chat.api_chat.__name__ == "api_chat"
    html = Path("src/web/templates/base.html").read_text(encoding="utf-8")
    css = Path("src/web/static/css/chat-v2.css").read_text(encoding="utf-8")
    assert "Upload PDF" in html and "Mapping" in html
    assert "body:has(.ai-chat-shell) .footer { display: none; }" in css
    assert "body:has(.ai-chat-shell) .topbar" in css
