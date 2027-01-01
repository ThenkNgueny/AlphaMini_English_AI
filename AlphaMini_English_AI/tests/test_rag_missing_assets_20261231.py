import pytest
from fastapi import HTTPException
from src.web import routes_rag as r

def test_no_dataset_does_not_load_embedder(monkeypatch):
    monkeypatch.setattr(r,"_rag_assets",lambda:(False,False))
    monkeypatch.setattr(r,"configured_embedder",lambda *a:pytest.fail("must not load E5 without canonical data"))
    with pytest.raises(HTTPException) as err:
        r.rag_search_from_kb(r.KBRagSearchIn(question="hobby",grade=7,volume=1,unit=1))
    assert err.value.status_code==404

def test_missing_index_does_not_load_embedder(monkeypatch):
    monkeypatch.setattr(r,"_rag_assets",lambda:(True,False))
    monkeypatch.setattr(r,"configured_embedder",lambda *a:pytest.fail("must not load E5 without index"))
    with pytest.raises(HTTPException) as err:
        r.kb_rag_query(r.KBRagQueryIn(question="hobby",grade=7,volume=1,unit=1))
    assert err.value.status_code==404

def test_status_reports_assets_not_ready(monkeypatch):
    monkeypatch.setattr(r,"_rag_assets",lambda:(False,False))
    status=r.rag_local_status()
    assert status["assets_ready"] is False
    assert status["canonical_dataset_present"] is False
    assert status["unavailable_reason"]=="canonical_dataset_missing"

