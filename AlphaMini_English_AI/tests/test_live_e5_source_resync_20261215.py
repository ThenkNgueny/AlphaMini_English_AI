"""Prevent regression of the 16-book E5 index and legitimate Unit 0 pages."""
import json
from pathlib import Path

from src.rag.kb_adapter import KBDataReader
from fastapi.testclient import TestClient
from src.web.app import app


ROOT=Path(__file__).resolve().parents[1]

def test_canonical_e5_index_has_all_registered_sources():
    d=json.loads((ROOT/"data/reports/rag/e5-corpus-sync.json").read_text("utf8"))
    assert d["status"]=="PASS"
    assert d["books_passed"]==d["books_expected"]==16
    assert d["units_indexed"]==170
    assert d["chunks_indexed"]>=170
    assert all(x["status"]=="PASS" for x in d["books"])
    a=json.loads((ROOT/"data/reports/rag/e5_index_compatibility_v1.json").read_text("utf8"))
    assert a["total"]==a["compatible"]==16
    assert a["mismatched"]=={}


def test_unit_zero_is_a_real_physical_page_outside_registered_unit_span():
    reader=KBDataReader()
    source,chunks=reader.chunks(7,1,unit=None)
    spans=reader._unit_pages(source)
    outside=[chunk for chunk in chunks if chunk.unit==0]
    assert outside
    assert all(chunk.page not in spans for chunk in outside)
    assert all(chunk.source_sha256==source.source_sha256 for chunk in outside)
    assert all(chunk.source_block_ids for chunk in outside)


def test_live_e5_http_returns_grade7_and_grade12_unit_scoped_citations():
    reader=KBDataReader()
    with TestClient(app) as client:
        for grade,volume,unit in ((7,1,1),(12,1,7)):
            source=reader.registered_source(grade,volume)
            response=client.post("/api/rag/search",json={
                "question":f"Unit {unit} learning activities",
                "grade":grade,"volume":volume,"unit":unit,"top_k":3
            })
            assert response.status_code==200,response.text[:350]
            data=response.json()
            assert data["embedding_model"]=="E5SmallEmbedder"
            assert data["count"]>0
            for h in data["hits"]:
                assert h["source_sha256"]==source.source_sha256
                assert h["grade"]==grade and h["volume"]==volume
                assert h["unit"]==unit
                assert h["source_block_ids"]

