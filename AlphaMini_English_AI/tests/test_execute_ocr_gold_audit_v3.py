"""OCR P2/P3/P4 audit safeguards; never self-certify Gold or OCR accuracy."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from scripts.execute_ocr_gold_audit_v3 import (
    OUTPUT,
    P4_COLUMNS,
    diagnostic_layer,
    levenshtein,
    manual_preserving_csv,
    original_sources,
    reviewed_cer_wer,
    truth_is_reviewed,
)


def test_canonical_contains_exact_sixteen_official_original_pdfs():
    sources, extras = original_sources()
    assert len(sources) == 16
    assert len(extras) == 1
    assert all(s["source_pdf_verified"] for s in sources)
    assert {(s["grade"], s["volume"]) for s in sources} == (
        {(1, 1), (2, 1)}
        | {(g, v) for g in (3, 4, 5, 6) for v in (1, 2)}
        | {(g, 1) for g in range(7, 13)}
    )
    assert all(s["pdf_path"].is_file() for s in sources)


@pytest.mark.parametrize("text,expected", [
    ("NO_CONTENT_EVIDENCE", "CONTENT_CLASSIFICATION_UNGROUNDED"),
    ("AMBIGUOUS_TOKEN_OR_SENTENCE", "LINGUISTIC_SEGMENTATION_AMBIGUOUS"),
    ("VOCABULARY_GATE_AMBIGUOUS", "VOCABULARY_SEMANTIC_CLASSIFICATION_AMBIGUOUS"),
])
def test_semantic_classification_is_not_mislabeled_as_proven_ocr_error(text, expected):
    obj = {"review_reasons": [text], "quality": {"needs_review": False}}
    assert diagnostic_layer(obj) == expected


def test_low_confidence_only_when_underlying_quality_flag_says_so():
    assert diagnostic_layer({"review_reasons": [],
                             "quality": {"needs_review": True}}) == "OCR_RECOGNITION_LOW_CONFIDENCE"
    assert diagnostic_layer({"review_reasons": [],
                             "quality": {"needs_review": False}}) == "OTHER_UNCERTAIN_CLASSIFICATION"


def _sample(**kw):
    result = {
        "source_sha256": "a" * 64, "page": "12", "block_id": "a1",
        "dataset_text": "Hello world", "reference_text": "", "pdf_checked": "",
        "reviewer": "", "review_decision": "", "review_note": "",
    }
    result.update(kw)
    return result


def test_ground_truth_is_not_synthesized():
    result = reviewed_cer_wer([_sample(), _sample(dataset_text="Hello")])
    assert result["status"] == "NOT_MEASURABLE_NO_INDEPENDENT_GROUND_TRUTH"
    assert result["CER"] is None and result["WER"] is None
    assert result["reviewed_samples"] == 0


def test_unreviewed_or_fake_reviewer_does_not_unlock_metrics():
    assert not truth_is_reviewed(_sample(
        reference_text="Hello world", pdf_checked="true",
        review_decision="APPROVED_MATCH", reviewer="Test Human",
        review_note="I reviewed the original PDF manually."
    ))
    assert not truth_is_reviewed(_sample(
        reference_text="Hello world", pdf_checked="false",
        review_decision="APPROVED_MATCH", reviewer="Nguyen Reviewer",
        review_note="I reviewed the original PDF manually."
    ))


def test_true_human_source_transcriptions_measure_exact_CER_and_WER():
    good = _sample(
        reference_text="Hello world", pdf_checked="true",
        review_decision="APPROVED_CORRECTION", reviewer="Nguyen Reviewer",
        review_note="Verified against the original printed PDF page."
    )
    output = reviewed_cer_wer([good, _sample()])
    assert output["status"] == "HUMAN_GROUND_TRUTH_AVAILABLE"
    assert output["reviewed_samples"] == 1
    assert output["CER"] == 0
    assert output["WER"] == 0
    error = reviewed_cer_wer([{**good, "dataset_text": "Hillo world"}])
    assert error["character_errors"] == 1
    assert error["reference_characters"] == 11
    assert error["CER"] == pytest.approx(1 / 11)
    assert error["word_errors"] == 1
    assert error["reference_words"] == 2
    assert error["WER"] == pytest.approx(.5)


def test_edit_distance_preserves_diacritics_and_uses_exact_sequence():
    assert levenshtein("kết quả", "ket qua") > 0
    assert levenshtein(["one", "two"], ["one", "too"]) == 1


def test_rerun_preserves_real_reviewer_only_if_source_text_same(tmp_path):
    p = tmp_path / "sample.csv"
    row = _sample(
        grade=4, volume=1, dataset_text="Hello world", reference_text="Hello, world!",
        reviewer="Nguyen Reviewer", pdf_checked="true",
        review_decision="APPROVED_CORRECTION",
        review_note="Verified punctuation on original printed PDF."
    )
    manual_preserving_csv(p, [row.copy()], P4_COLUMNS)
    updated = _sample(grade=4, volume=1, dataset_text="Hello world")
    manual_preserving_csv(p, [updated], P4_COLUMNS)
    with p.open(encoding="utf-8-sig", newline="") as f:
        stored = list(csv.DictReader(f))[0]
    assert stored["reference_text"] == "Hello, world!"
    assert stored["reviewer"] == "Nguyen Reviewer"
    changed = _sample(grade=4, volume=1, dataset_text="Different!")
    manual_preserving_csv(p, [changed], P4_COLUMNS)
    with p.open(encoding="utf-8-sig", newline="") as f:
        stored = list(csv.DictReader(f))[0]
    assert stored["reference_text"] == ""
    assert stored["reviewer"] == ""


def test_generated_machine_report_never_claims_Gold():
    report_path = OUTPUT / "summary.json"
    if not report_path.exists():
        pytest.skip("Audit not yet run")
    result = json.loads(report_path.read_text("utf8"))
    assert result["pdf_source_verified"] == 16
    assert result["p2"]["all_unique_gold_blocks"] == 95
    assert result["p2"]["direct_flagged_blocks"] == 11
    assert result["p3"]["flagged_blocks"] == 7562
    assert result["p4"]["acceptance_allowed"] is False
    assert result["invariants"]["fuseki_written"] is False
    assert result["invariants"]["auto_approved_human_review"] is False
    assert result["p3"]["ocr_quality_flagged_blocks"] == 20724
    assert result["p3"]["overlap_content_and_ocr_quality"] == 2799
    assert result["p3"]["unique_flagged_blocks"] == 25487


def test_p4_samples_cover_all_books_and_four_distinct_risk_strata():
    from collections import Counter
    rows = []
    with (OUTPUT / "p4_stratified_ground_truth.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 192
    by_book = Counter((r["grade"], r["volume"]) for r in rows)
    assert len(by_book) == 16
    assert set(by_book.values()) == {12}
    for book in by_book:
        strata = Counter(r["sample_stratum"] for r in rows
                         if (r["grade"], r["volume"]) == book)
        assert strata == {"OCR_QUALITY_ONLY": 4, "CONTENT_ONLY": 3,
                          "BOTH_WARNINGS": 2, "CLEAN_CONTROL": 3}


def test_direct_visual_spotcheck_marks_multiline_titles_not_approved():
    result = json.loads((OUTPUT / "p2_direct_11_visual_observations.json").read_text("utf8"))
    assert result["status"] == "MODEL_ASSISTED_VISUAL_SPOTCHECK_NOT_HUMAN_OR_INDEPENDENT_GOLD"
    assert len(result["cases"]) == 11
    assert result["full_title_fragment_cases"] == 2
    assert { (r["grade"], r["volume"], r["pdf_page"]) for r in result["cases"]
             if r["finding"] == "TITLE_FRAGMENT_ACROSS_BLOCKS" } == {(4, 1, 70), (5, 2, 65)}
    assert all(r["human_pdf_checked"] is False for r in result["cases"])


def test_ocr_acceptance_gate_remains_blocked_without_reference_data():
    gate = json.loads((OUTPUT / "acceptance_gate.json").read_text("utf8"))
    assert gate["status"] == "OCR_ACCEPTANCE_BLOCKED_REVIEW_NOT_COMPLETE"
    assert gate["p2"]["human_verified"] == 0
    assert gate["p3"]["ocr_quality_flagged"] == 20724
    assert gate["p3"]["ocr_quality_human_dispositioned"] == 0
    assert gate["p4"]["reviewed_samples"] == 0
    assert gate["p4"]["CER"] is None and gate["p4"]["WER"] is None


def test_reviewer_cannot_forge_ocr_source_text_or_sha_in_csv():
    from scripts.score_ocr_gold_review_v1 import validate_review_row_source_text
    from scripts.execute_ocr_gold_audit_v3 import sha_text
    block = {"document_id": "a" * 64, "page_number": 12,
             "block_id": "a1", "normalized_text": "Hello world"}
    row = _sample(source_block_sha256=sha_text("Hello world"))
    validate_review_row_source_text(row, block, text_col="dataset_text")
    with pytest.raises(ValueError, match="TAMPERED"):
        validate_review_row_source_text(
            {**row, "dataset_text": "Invented OCR text"}, block,
            text_col="dataset_text"
        )
    with pytest.raises(ValueError, match="SHA_TAMPERED"):
        validate_review_row_source_text(
            {**row, "source_block_sha256": "f" * 64}, block,
            text_col="dataset_text"
        )


def test_unit_title_reconstruction_proposals_do_not_edit_sources():
    report = json.loads((OUTPUT / "p2_unit_title_reconstruction_proposals_v1.json").read_text("utf8"))
    assert report["status"] == "PROPOSED_ONLY_NO_CANONICAL_KB_MUTATION"
    assert len(report["proposals"]) == 2
    for proposal in report["proposals"]:
        assert proposal["proposed_full_unit_title"] == "Our summer holidays"
        assert proposal["existing_block_texts"][0].casefold() == "our summer"
        assert proposal["existing_block_texts"][2].casefold() == "holidays"
        assert proposal["status"] == "PENDING_INDEPENDENT_HUMAN_PDF_REVIEW"
        assert proposal["human_gold_approved"] is False

