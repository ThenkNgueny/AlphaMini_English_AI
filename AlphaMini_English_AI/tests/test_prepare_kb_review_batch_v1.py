import json
from pathlib import Path

import pytest

from scripts.prepare_kb_review_batch_v1 import build


def test_review_batch_keeps_provenance_and_does_not_certify(tmp_path: Path):
    ocr = tmp_path / "ocr.jsonl"
    entries = [
        {"status": "NEEDS_HUMAN_VERIFICATION", "source_sha256": "abc", "block_id": "b1", "page_number": 2, "grade": 6, "priority": "high", "confidence": 0.5},
        {"status": "NEEDS_HUMAN_VERIFICATION", "source_sha256": "def", "block_id": "b2", "page_number": 3, "grade": 7, "priority": "standard", "confidence": 0.7},
        {"status": "NEEDS_HUMAN_VERIFICATION", "source_sha256": "abc", "block_id": "b3", "page_number": 4, "grade": 6, "priority": "critical", "confidence": 0.8},
    ]
    ocr.write_text("\n".join(json.dumps(item) for item in entries), encoding="utf-8")
    senses = tmp_path / "senses.json"
    senses.write_text(json.dumps({"candidates": [{"form": "book", "glossary_source_rows": 2}, {"form": "read", "glossary_source_rows": 0}]}), encoding="utf-8")
    output = tmp_path / "result.json"
    report = build(ocr, senses, output, limit=2)
    assert len(report["ocr_review_batch"]) == 2
    assert {r["grade"] for r in report["ocr_review_batch"]} == {6, 7}
    assert report["ocr_pending_total"] == 3
    assert report["word_sense_pending_total"] == 2
    assert report["word_sense_review_batch"][0]["form"] == "book"
    assert report["status"] == "CANDIDATES_ONLY_NOT_HUMAN_APPROVED"
    assert json.loads(output.read_text(encoding="utf-8")) == report


def test_review_batch_rejects_ocr_without_source(tmp_path: Path):
    ocr = tmp_path / "ocr.jsonl"
    ocr.write_text(json.dumps({"status":"NEEDS_HUMAN_VERIFICATION","grade":6,"page_number":1}) + "\n", encoding="utf-8")
    senses = tmp_path / "senses.json"
    senses.write_text('{"candidates":[]}', encoding="utf-8")
    with pytest.raises(ValueError, match="provenance"):
        build(ocr, senses, tmp_path / "out.json")
    assert not (tmp_path / "out.json").exists()
