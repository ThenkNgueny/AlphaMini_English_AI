"""Regression for intermittent /api/chat/source 503 on large Fuseki KB.

Status polling must not enumerate millions of triples to compute an exact count,
and must not resolve the same selected Dataset twice in one request.
"""
from __future__ import annotations

from types import SimpleNamespace

from src.web import fuseki_selection
from src.web import chat_dataset_router
from src.web import routes_chat
from src.web.qa_backend_v3 import QASelection
from src.question_answering.service import ConversationContext


def test_inspection_is_fast_and_does_not_fabricate_triple_count(monkeypatch):
    calls = []

    class Client:
        def __init__(self, **kwargs):
            assert kwargs["dataset"] == "AlphaminiEnglishAi"

        def query(self, query):
            calls.append(query)
            if "SELECT ?g WHERE" in query:
                return {"results": {"bindings": [{"g": {"value": "urn:alphamini:kb-v3:grade-catalogue"}}]}}
            if query.lstrip().startswith("ASK"):
                return {"boolean": True}
            raise AssertionError("Expensive graph-scan/COUNT query executed")

    monkeypatch.setattr(fuseki_selection, "validate_dataset_name", lambda name: name)
    monkeypatch.setattr(fuseki_selection, "FusekiClient", Client)
    info = fuseki_selection.inspect_dataset("AlphaminiEnglishAi")
    assert info.ready
    assert info.triples is None
    assert info.public()["triples"] is None
    assert len(calls) == 2


def test_empty_dataset_stays_unready(monkeypatch):
    class Client:
        def __init__(self, **kwargs):
            pass

        def query(self, query):
            if query.lstrip().startswith("ASK"):
                return {"boolean": False}
            return {"results": {"bindings": []}}

    monkeypatch.setattr(fuseki_selection, "validate_dataset_name", lambda name: name)
    monkeypatch.setattr(fuseki_selection, "FusekiClient", Client)
    info = fuseki_selection.inspect_dataset("Empty")
    assert info.ready is False
    assert info.public()["qa_mode"] == "empty"


def test_prevalidated_dataset_is_not_resolved_twice(monkeypatch):
    info = fuseki_selection.DatasetInfo(
        "AlphaminiEnglishAi", ("urn:alphamini:kb-v3:source:" + "a" * 64,),
        triples=None, has_data=True,
    )
    def reject_duplicate(*args, **kwargs):
        raise AssertionError("Double Fuseki selection lookup")

    monkeypatch.setattr(chat_dataset_router, "resolve_selection", reject_duplicate)
    dummy_service = SimpleNamespace()
    monkeypatch.setattr(chat_dataset_router, "create_web_qa", lambda context: QASelection(
        dummy_service, "v3-read-only", "AlphaminiEnglishAi"
    ))
    selection = chat_dataset_router.choose_web_qa(
        ConversationContext(), dataset=info.name, resolved=(info, None),
    )
    assert selection.service is dummy_service
    assert selection.backend == "v3-read-only"
