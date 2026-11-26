"""Single Fuseki Dataset invariant after v3 source graph migration.

All tests are offline, never create a Fuseki database, start a server, publish
graphs or mutate the user's existing project/chat sessions.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from rdflib import Graph, URIRef, Literal

from scripts.ensure_v3_qa_dataset import ensure_qa_dataset
from scripts.migrate_v3_to_primary import _source_allowed, CANDIDATES
from src.kb.publication_guard import ProductionPublishBlocked
from src.web import qa_backend_v3
from src.question_answering.service import ConversationContext
from src.ingestion.grade_collections import build_collections
from src.question_answering.grade_collection_scope import build_v3_graph_index


def test_main_is_fixed_even_with_obsolete_stage_env_vars(monkeypatch):
    class FakePrimary:
        def __init__(self, *, endpoint, dataset, timeout):
            assert endpoint=="http://127.0.0.1:3030"
            assert dataset=="AlphaminiEnglishAi"
            self.dataset=dataset
        def ping(self):
            return True
        def query(self, q):
            idx=build_v3_graph_index(build_collections())
            return {"results":{"bindings":[
                {"g":{"value":g}} for g in idx.dataset_graphs+[idx.catalogue_graph]
            ]}}
    monkeypatch.setenv("ALPHAMINI_QA_V3_DATASET","AlphaminiTestV3")
    monkeypatch.setenv("ALPHAMINI_QA_BACKEND","auto")
    monkeypatch.setenv("ALPHAMINI_QA_V3_URL","http://127.0.0.1:3030")
    monkeypatch.setattr(qa_backend_v3,"FusekiClient",FakePrimary)
    selected=qa_backend_v3.create_web_qa(ConversationContext())
    assert selected.dataset=="AlphaminiEnglishAi"
    assert len(selected.service._index.dataset_graphs)==len(build_v3_graph_index(build_collections()).dataset_graphs)


@pytest.mark.parametrize("bad",[
    "http://127.0.0.1:3033",
    "http://example.org:3030",
    "https://127.0.0.1:3030",
    "http://127.0.0.1:3030/AlphaminiTestV3",
])
def test_web_qa_disallows_nonprimary_server(monkeypatch,bad):
    monkeypatch.setenv("ALPHAMINI_QA_V3_URL",bad)
    with pytest.raises(PermissionError):
        qa_backend_v3.create_web_qa(ConversationContext())


def test_legacy_qa_backend_cannot_bypass_primary_routing(monkeypatch):
    monkeypatch.setenv("ALPHAMINI_QA_BACKEND","legacy")
    with pytest.raises(RuntimeError,match="disabled"):
        qa_backend_v3.create_web_qa(ConversationContext())


def test_no_dataset_provisioning_from_legacy_helper(monkeypatch):
    monkeypatch.setattr("scripts.ensure_v3_qa_dataset.list_datasets",
                        lambda _: {"/AlphaminiEnglishAi"})
    result=ensure_qa_dataset(create=False)
    assert result["qa_dataset"]=="AlphaminiEnglishAi"
    assert result["dataset_created"] is False
    with pytest.raises(PermissionError,match="disabled"):
        ensure_qa_dataset(create=True)
    with pytest.raises(PermissionError):
        ensure_qa_dataset(dataset="AlphaminiTestV3",create=False)


def test_migration_rejects_unknown_or_fake_source_graph_names():
    source_shas={"a"*64}
    assert _source_allowed("urn:alphamini:kb-v3:source:"+"a"*64,source_shas)
    assert all(_source_allowed(uri,source_shas) for uri in CANDIDATES)
    assert not _source_allowed("urn:alphamini:kb-v3:source:"+"b"*64,source_shas)
    assert not _source_allowed("urn:alphamini:kb-v3:test:synthetic",source_shas)
    assert not _source_allowed("urn:alphamini:web:old",source_shas)


def test_primary_incremental_write_without_approval_fails_before_any_put(
    monkeypatch,tmp_path,
):
    import scripts.sync_v3_primary as sync
    graph=Graph()
    graph.add((URIRef("urn:a"),URIRef("urn:p"),Literal("source")))
    uri="urn:alphamini:kb-v3:source:"+"a"*64
    monkeypatch.setattr(sync,"_validated_candidates",lambda:{uri:graph})
    monkeypatch.setattr(sync,"_counts",lambda _: {})
    monkeypatch.setattr(sync,"_get_rdf",lambda *args, **kwargs:
                        pytest.fail("No source graph expected for missing primary"))
    monkeypatch.delenv("ALPHAMINI_PRODUCTION_PUBLISH_APPROVED",raising=False)
    result=sync.sync_primary(execute=False)
    assert result["dataset"]=="AlphaminiEnglishAi"
    assert result["updates"]==[uri]
    with pytest.raises(ProductionPublishBlocked):
        sync.sync_primary(execute=True)
    assert not list(tmp_path.iterdir())


def test_launcher_cannot_start_secondary_fuseki_or_auto_sync_stage():
    source=Path("scripts/launch_qa_v3.ps1").read_text(encoding="utf8")
    assert "3033" not in source
    assert "Start-Process" not in source
    assert "sync_v3_isolated" not in source
    assert "AlphaminiTestV3" not in source
    assert "AlphaminiEnglishAi" in source
    assert "scripts.start_web" in source


def test_web_health_dataset_stays_primary_even_if_env_is_stale(monkeypatch):
    from src.web.app import app
    monkeypatch.setenv("FUSEKI_DATASET","AlphaminiTestV3")
    monkeypatch.setenv("FUSEKI_BASE_URL","http://127.0.0.1:3033")
    with TestClient(app) as client:
        response=client.get("/health")
        assert response.status_code==200
        body=response.json()
        assert body["fuseki_dataset"]=="AlphaminiEnglishAi"
        assert body["fuseki_url"]=="http://127.0.0.1:3030"
