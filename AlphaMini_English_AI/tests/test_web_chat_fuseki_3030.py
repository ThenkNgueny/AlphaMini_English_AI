"""One Chat Dataset on Fuseki :3030, while old staging writer stays isolated."""
from __future__ import annotations

import pytest

from scripts.ensure_v3_qa_dataset import ensure_qa_dataset
from scripts.sync_v3_isolated import require_isolated
from src.web import qa_backend_v3
from src.question_answering.service import ConversationContext


def test_shared_server_production_dataset_never_allowed_for_v3_writer():
    require_isolated("http://127.0.0.1:3030","AlphaminiTestV3")
    with pytest.raises(PermissionError):
        require_isolated("http://127.0.0.1:3030","AlphaminiEnglishAi")
    with pytest.raises(PermissionError):
        require_isolated("http://127.0.0.1:3033","AlphaminiTestV3")


def test_provisioner_status_does_not_modify_3030_datasets(monkeypatch):
    monkeypatch.setattr("scripts.ensure_v3_qa_dataset.list_datasets",
                        lambda _: {"/AlphaminiEnglishAi","/AlphaminiTestV3"})
    report=ensure_qa_dataset(create=False)
    assert report["status"]=="ALREADY_EXISTS"
    assert report["production_modified"] is False


def test_provisioner_refuses_untrusted_server_without_existing_production(monkeypatch):
    monkeypatch.setattr("scripts.ensure_v3_qa_dataset.list_datasets",
                        lambda _: set())
    with pytest.raises(PermissionError,match="Creation"):
        ensure_qa_dataset(create=True)


def test_web_qa_auto_uses_3030_only(monkeypatch):
    from src.question_answering.grade_collection_scope import build_v3_graph_index
    from src.ingestion.grade_collections import build_collections

    class FakeClient:
        def __init__(self, *, endpoint, dataset, timeout):
            assert endpoint=="http://127.0.0.1:3030"
            assert dataset=="AlphaminiEnglishAi"
            self.endpoint=endpoint
            self.dataset=dataset

        def ping(self):
            return True

        def query(self, sparql):
            idx=build_v3_graph_index(build_collections())
            uris=idx.dataset_graphs+[idx.catalogue_graph]
            return {"results":{"bindings":[{"g":{"value":uri}} for uri in uris]}}

    monkeypatch.setenv("ALPHAMINI_QA_BACKEND","auto")
    monkeypatch.delenv("ALPHAMINI_QA_V3_URL",raising=False)
    monkeypatch.setattr(qa_backend_v3,"FusekiClient",FakeClient)
    selected=qa_backend_v3.create_web_qa(ConversationContext())
    assert selected.backend=="v3-read-only"
    assert selected.dataset=="AlphaminiEnglishAi"
    assert len(selected.service._index.dataset_graphs)==len(build_v3_graph_index(build_collections()).dataset_graphs)


def test_chat_refuses_3033_and_ignores_old_stage_env_override(monkeypatch):
    monkeypatch.setenv("ALPHAMINI_QA_BACKEND","v3")
    monkeypatch.setenv("ALPHAMINI_QA_V3_URL","http://127.0.0.1:3033")
    with pytest.raises(PermissionError):
        qa_backend_v3.create_web_qa(ConversationContext())
    monkeypatch.setenv("ALPHAMINI_QA_V3_URL","http://127.0.0.1:3030")
    monkeypatch.setenv("ALPHAMINI_QA_V3_DATASET","AlphaminiTestV3")
    from src.ingestion.grade_collections import build_collections
    from src.question_answering.grade_collection_scope import build_v3_graph_index
    class FakeMainClient:
        def __init__(self, *, endpoint, dataset, timeout):
            assert endpoint=="http://127.0.0.1:3030"
            assert dataset=="AlphaminiEnglishAi"
            self.dataset=dataset
        def ping(self):
            return True
        def query(self, query):
            idx=build_v3_graph_index(build_collections())
            return {"results":{"bindings":[
                {"g":{"value":uri}} for uri in idx.dataset_graphs+[idx.catalogue_graph]
            ]}}
    monkeypatch.setattr(qa_backend_v3,"FusekiClient",FakeMainClient)
    selected=qa_backend_v3.create_web_qa(ConversationContext())
    assert selected.dataset=="AlphaminiEnglishAi"
