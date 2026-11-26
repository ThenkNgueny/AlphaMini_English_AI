"""No automatic human approvals in source-pinned semantic acceptance aids."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import prepare_semantic_acceptance_batches_v3 as batch
from scripts import propose_qa_replacements_v3 as replace


def test_identity_kind_is_scoped_not_inferred_from_word_surface():
    assert batch._identity_kind("GS-VOCAB-cup") == "VOCAB"
    assert batch._identity_kind("GS-EXERCISE-something") == "EXERCISE"
    assert batch._identity_kind("unexpected") == "OTHER"


def test_part_of_speech_hint_only_when_explicitly_next_to_headword():
    assert batch._source_pos_hint("medicine", "medicine (n) thuốc") == "n"
    assert batch._source_pos_hint("run", "run (v) chạy") == "v"
    assert batch._source_pos_hint("medicine", "medicine thứ gì đó (n)") is None
    assert batch._source_pos_hint("run", "running (n) something") is None
    assert batch._source_pos_hint("book", "book / Mary's") is None


def test_missing_source_block_fails_closed():
    with pytest.raises(ValueError, match="missing physical SourceBlock"):
        batch._context({"blocks": {}}, "nonexistent")


def test_full_corpus_review_batches_are_evidence_pinned_and_pending(tmp_path):
    result = batch.create_batches(output_root=tmp_path)
    assert result["identity"]["pending"] == 678
    assert result["identity"]["by_entity_kind"]["VOCAB"] == 648
    assert result["word_sense"]["pending"] == 2751
    assert result["gold_qa"]["candidate_count"] == 288
    assert result["gold_qa"]["approved_independently"] == 0
    assert result["annotations_changed"] is False
    assert result["gold_generated"] is False
    assert result["fuseki_modified"] is False

    i = [json.loads(line) for line in (
        tmp_path / "identity_678_source_review_batch_20261112.jsonl"
    ).read_text(encoding="utf8").splitlines()]
    s = [json.loads(line) for line in (
        tmp_path / "word_sense_2751_source_review_batch_20261112.jsonl"
    ).read_text(encoding="utf8").splitlines()]
    q = [json.loads(line) for line in (
        tmp_path / "gold_qa_288_pdf_review_batch_20261112.jsonl"
    ).read_text(encoding="utf8").splitlines()]
    assert len(i) == 678 and len(s) == 2751 and len(q) == 288
    assert all(x["original_pdf_review_required"] for x in i+s+q)
    assert all(x["human_review_status"] == "PENDING" for x in i+s+q)
    assert all(x["semantic_identity_proposal"] ==
               "REVIEW_REQUIRED_NOT_AUTOMATICALLY_SAME" for x in i)
    assert all(x["meaning_vi_reviewed"] is None for x in s)
    assert all(not x["automatically_approved"] for x in q)
    assert sum("FRONT_MATTER_PDF_REVIEW" in x["issues_to_review"]
               for x in q) == 19
    assert sum(x["expected_empty"] for x in q) == 32


def test_supplemental_qa_are_unapproved_complete_source_backed(tmp_path):
    out = tmp_path / "supplemental.json"
    report = replace.produce(out=out)
    assert report["candidate_count"] == 64
    assert len(report["per_source"]) == 8
    assert set(report["per_source"].values()) == {8}
    assert report["independent_approvals"] == 0
    j = json.loads(out.read_text(encoding="utf-8"))
    assert j["source_grounding_issues"] == 0
    assert j["status"] == "SUPPLEMENTAL_DRAFT_NOT_GOLD"
    assert all(c["review_status"] == "PENDING" for c in j["cases"])
    assert len(set(c["question"] for c in j["cases"])) == 64
    assert all(c["page"] >= 7 for c in j["cases"])



def test_curated_255_qa_pool_keeps_gold_pending_and_does_not_mutate_draft(tmp_path):
    from scripts import curate_gold_review_pool_v3 as curator
    from scripts.review_qa_gold_v3 import stats
    output = tmp_path / "pending_review.json"
    result = curator.create(out=output)
    assert result["case_count"] == 255
    assert result["source_books"] == 8
    assert result["negative_cases"] == 32
    assert result["approved_by_automation"] == 0
    assert result["languages"]["en"] >= 50
    assert result["languages"]["vi"] >= 50
    data = json.loads(output.read_text(encoding="utf-8"))
    assert data["independent_gold_qa_approved"] is False
    assert all(case["review_status"] == "PENDING" for case in data["cases"])
    assert stats(output)["pending"] == 255
    with pytest.raises(FileExistsError, match="never overwrite"):
        curator.create(out=output)
