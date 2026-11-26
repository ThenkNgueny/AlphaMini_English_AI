"""Physical SHA/page/SourceBlock proof is not semantic or teacher approval."""
from __future__ import annotations

import json
from pathlib import Path

from src.kb.source_assertion_contract_v1 import (
    _verified_blocks, verify_assertion_rows,
)

G1 = "urn:alphamini:kb-v3:source:16c56ba97ee9c2a2602a50f793865a0ea3a5eda8d0fb991b840efc6cb0ba0a4c"
B1 = "d16c56ba97ee9c2a2602a50f7-p0008-b0006"


def test_valid_original_block_has_exact_source_identity_not_reviewed_meaning():
    report = verify_assertion_rows([
        {"kind": "usage_example", "graph": G1, "block": B1,
         "page": "8", "grade": "1", "volume": "1",
         "content_review": "raw_ocr_not_content_reviewed"},
    ])
    assert report["status"] == "ALL_DIRECT_SOURCE_IDS_VERIFIED"
    assert report["counts"]["SOURCE_BLOCK_ID_VERIFIED"] == 1
    assert report["semantic_facts_teacher_approved"] is False
    assert report["review_levels"]["raw_ocr_not_content_reviewed"] == 1


def test_wrong_page_or_block_fails_identity_without_faking_provenance():
    rows = [
        {"graph": G1, "block": B1, "page": 99999, "grade": 1, "volume": 1},
        {"graph": G1, "block": "made-up-block", "page": 8, "grade": 1, "volume": 1},
    ]
    proof = verify_assertion_rows(rows)
    assert proof["status"] == "SOURCE_IDENTITY_ISSUES"
    assert proof["counts"]["INVALID_SOURCE_IDENTITY"] == 2
    assert len(proof["issues"]) == 2


def test_cross_book_grade_swap_and_foreign_sha_are_rejected():
    proof = verify_assertion_rows([
        {"graph": G1, "block": B1, "page": 8, "grade": 8, "volume": 1},
        {"graph": "urn:alphamini:kb-v3:source:" + "f" * 64,
         "block": B1, "page": 8, "grade": 1, "volume": 1},
    ])
    assert proof["status"] == "SOURCE_IDENTITY_ISSUES"
    assert proof["counts"]["INVALID_SOURCE_IDENTITY"] == 2


def test_aggregate_is_not_direct_proof_and_no_rows_are_not_absence():
    derived = verify_assertion_rows([
        {"graph": "urn:alphamini:kb-v3:cross-grade-evidence-index",
         "kind": "count", "value": "2"}
    ])
    assert derived["status"] == "MIXED_OR_DERIVED_EVIDENCE"
    assert derived["counts"]["DERIVED_OR_UNANCHORED"] == 1
    assert verify_assertion_rows([])["status"] == "NO_ROWS_NO_ABSENCE_PROOF"


def test_mixed_source_and_aggregated_rows_keep_both_dimensions():
    proof = verify_assertion_rows([
        {"graph": G1, "block": B1, "page": 8},
        {"kind": "count", "value": "6"},
    ])
    assert proof["status"] == "MIXED_OR_DERIVED_EVIDENCE"
    assert proof["counts"]["SOURCE_BLOCK_ID_VERIFIED"] == 1
    assert proof["counts"]["DERIVED_OR_UNANCHORED"] == 1


def test_real_chat_api_exposes_checked_source_ids_without_gold_claim(
        tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from src.web.app import app
    from src.web import db as webdb

    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "assertion-api.sqlite")
    with TestClient(app) as client:
        response = client.post("/api/chat", json={
            "question": "Cho một câu tiếng Anh có nguồn trong Unit 1 lớp 1 tập 1.",
            "kb_enabled": True, "rag_enabled": False,
            "ollama_enabled": False,
        })
    assert response.status_code == 200
    info = response.json()["kb_telemetry"]["assertion_evidence"]
    assert info["status"] == "ALL_DIRECT_SOURCE_IDS_VERIFIED"
    assert info["rows_checked"] == 1
    assert info["counts"]["SOURCE_BLOCK_ID_VERIFIED"] == 1
    assert info["semantic_facts_teacher_approved"] is False


def test_cache_version_key_invalidates_after_dataset_json_changes(tmp_path):
    path = tmp_path / "dataset.json"
    path.write_text(json.dumps({
        "pages": [{"page_number": 1, "blocks": [
            {"block_id": "blockA", "normalized_text": "Original"}
        ]}]
    }), encoding="utf8")
    st1 = path.stat()
    before = _verified_blocks(str(path), st1.st_size, st1.st_mtime_ns)
    path.write_text(json.dumps({
        "pages": [{"page_number": 1, "blocks": [
            {"block_id": "blockB", "normalized_text": "Changed longer"}
        ]}]
    }), encoding="utf8")
    st2 = path.stat()
    after = _verified_blocks(str(path), st2.st_size, st2.st_mtime_ns)
    assert "blockA" in before and "blockA" not in after
    assert "blockB" in after
