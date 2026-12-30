"""Strict readiness score over independently reviewed P2/P3/P4 evidence sheets.

This command is read-only against originals and never approves OCR/Gold.
Produces updated acceptance_gate.json from reviewer attestations.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from scripts.execute_ocr_gold_audit_v3 import (
    OUTPUT, ROOT, OFFICIAL, QUEUE, CANDIDATES,
    load, sha_file, sha_text, normalized_for_metric, reviewed_cer_wer,
    truth_is_reviewed, atomic_json, candidate_semantic_sha256,
)

SOURCE_LOCK = "source_sha256"

def read_csv(path: Path) -> list[dict]:
    if not path.is_file():
        raise ValueError("MISSING_REVIEW_SHEET: " + str(path))
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))

def is_true(value) -> bool:
    return str(value).casefold() in ("1", "true", "yes")

def approved_human(row: dict) -> bool:
    reviewer = (row.get("reviewer") or "").strip()
    return (
        reviewer.casefold() not in {"gpt", "ai", "llm", "auto", "test human", "machine", "automated"}
        and len(reviewer) >= 3
        and len((row.get("review_note") or "").strip()) >= 15
    )

def validate_review_row_source_text(row: dict, source_block: dict, *, text_col: str) -> None:
    if (str(row.get(text_col) or "") != str(source_block.get("normalized_text") or "")
            or int(row["page"]) != int(source_block["page_number"])
            or row["source_sha256"] != source_block.get("document_id")
            or row["block_id"] != source_block.get("block_id")):
        raise ValueError("REVIEW_ROW_TEXT_OR_PROVENANCE_TAMPERED: " + str(row.get("block_id")))
    if text_col == "dataset_text" and row.get("source_block_sha256") != sha_text(row[text_col]):
        raise ValueError("REVIEW_ROW_TEXT_SHA_TAMPERED: " + str(row.get("block_id")))


def evaluate() -> dict:
    report = load(OUTPUT / "summary.json")
    source = report["immutable_inputs"]
    for path, field in (
        (OFFICIAL, "official_sources_sha256"),
        (QUEUE, "gold_ocr_queue_sha256"),
        (CANDIDATES, "gold_candidates_sha256"),
    ):
        if sha_file(path) != source[field]:
            if (path == CANDIDATES
                    and source.get("gold_candidates_semantic_sha256")
                    and candidate_semantic_sha256(load(path)) ==
                        source["gold_candidates_semantic_sha256"]):
                continue  # only review metadata (or serialization) changed
            raise ValueError("PINNED_INPUT_CHANGED: " + str(path))
    sources = {
        (item["sha256"], item["grade"], item["volume"]): item
        for item in report["source_books"]
    }
    p2 = read_csv(OUTPUT / "p2_gold_95_review.csv")
    p3 = read_csv(OUTPUT / "p3_ocr_7562_triage.csv")
    p3_quality = read_csv(OUTPUT / "p3_ocr_quality_20724_triage.csv")
    p4 = read_csv(OUTPUT / "p4_stratified_ground_truth.csv")
    if len(p2) != 95 or len(p3) != 7562 or len(p3_quality) != 20724 or len(p4) != 192:
        raise ValueError("REVIEW_ROWS_CHANGED_OR_MISSING")
    if len({(r["source_sha256"], r["page"], r["block_id"]) for r in p2}) != 95:
        raise ValueError("DUPLICATED_SOURCE_ANCHORS_P2")
    if len({(r["source_sha256"], r["page"], r["block_id"]) for r in p3}) != 7562:
        raise ValueError("DUPLICATED_SOURCE_ANCHORS_P3")
    if len({(r["source_sha256"], r["page"], r["block_id"]) for r in p3_quality}) != 20724:
        raise ValueError("DUPLICATED_SOURCE_ANCHORS_P3_OCR_QUALITY")
    if len({(r["source_sha256"], r["page"], r["block_id"]) for r in p4}) != 192:
        raise ValueError("DUPLICATED_SOURCE_ANCHORS_P4")
    for row in p2 + p3 + p3_quality + p4:
        key = (row["source_sha256"], int(row["grade"]), int(row["volume"]))
        if key not in sources:
            raise ValueError("REVIEW_ROW_UNKNOWN_OFFICIAL_SOURCE")
    source_hash_errors = []
    for item in report["source_books"]:
        pdf = ROOT / "data/canonical" / ("s-" + item["sha256"][:32]) / "sources/original.pdf"
        canonical = ROOT / "data/canonical" / ("s-" + item["sha256"][:32]) / "canonical.json"
        dataset = ROOT / "data/datasets" / ("ds-" + item["sha256"][:16]) / "dataset.json"
        for path, expected in ((pdf, item["sha256"]),
                               (canonical, item["canonical_sha256"]),
                               (dataset, item["dataset_sha256"])):
            if not path.is_file() or sha_file(path) != expected:
                source_hash_errors.append(str(path))
    if source_hash_errors:
        raise ValueError("SOURCE_SNAPSHOT_CHANGED:" + "|".join(source_hash_errors[:3]))
    # A reviewer must never be able to alter OCR in the evidence CSV and then
    # certify the altered text. Independently rebind every row to the immutable
    # Dataset SHA/page/block before calculating any human metrics.
    dataset_blocks = {}
    for item in report["source_books"]:
        d = load(ROOT / "data/datasets" / ("ds-" + item["sha256"][:16]) / "dataset.json")
        for page in d["pages"]:
            for block in page["blocks"]:
                dataset_blocks[(item["sha256"], int(page["page_number"]), block["block_id"])] = block
    for rows, col in ((p2, "source_text"), (p3, "normalized_text"),
                      (p3_quality, "normalized_text"), (p4, "dataset_text")):
        for row in rows:
            key = (row["source_sha256"], int(row["page"]), row["block_id"])
            block = dataset_blocks.get(key)
            if not block:
                raise ValueError("REVIEW_ROW_MISSING_SOURCE_BLOCK: " + row["block_id"])
            validate_review_row_source_text(row, block, text_col=col)
    p2_valid = 0
    p2_corrected = 0
    p2_approved_match = 0
    p2_rejected = 0
    for row in p2:
        if row.get("review_decision") == "REJECTED":
            p2_rejected += 1
        if not approved_human(row) or not is_true(row.get("pdf_checked")):
            continue
        if not all(is_true(row.get(field)) for field in (
            "unit_title_verified", "unit_number_verified", "reading_order_verified"
        )):
            continue
        actual = normalized_for_metric(row.get("source_text") or "")
        reference = normalized_for_metric(row.get("reference_text") or "")
        if row.get("review_decision") == "APPROVED_MATCH" and actual == reference and reference:
            p2_valid += 1
            p2_approved_match += 1
        elif row.get("review_decision") == "APPROVED_CORRECTION" and reference and actual != reference:
            p2_valid += 1
            p2_corrected += 1
    # P3 is a diagnostic queue, not 7,562 proven OCR transcription errors.
    allowed_p3 = {
        "HUMAN_CONFIRMED_TEXT_AND_CLASSIFICATION",
        "HUMAN_CONFIRMED_OCR_TEXT_SEMANTIC_CLASSIFICATION_PENDING",
        "HUMAN_CONFIRMED_NON_LESSON_MATERIAL",
        "HUMAN_CORRECTED_OCR_IN_REVIEW_LAYER",
        "HUMAN_CONFIRMED_OCR_TEXT",
    }
    p3_valid = 0
    p3_corrected = 0
    p3_semantic_pending = 0
    for row in p3:
        decision = row.get("decision") or ""
        if decision not in allowed_p3 or not approved_human(row):
            continue
        if decision == "HUMAN_CORRECTED_OCR_IN_REVIEW_LAYER":
            if not (row.get("corrected_text") or "").strip():
                continue
            p3_corrected += 1
        if decision == "HUMAN_CONFIRMED_OCR_TEXT_SEMANTIC_CLASSIFICATION_PENDING":
            p3_semantic_pending += 1
        p3_valid += 1
    p3_quality_valid = 0
    p3_quality_corrected = 0
    for row in p3_quality:
        if (row.get("decision") or "") not in allowed_p3 or not approved_human(row):
            continue
        if row["decision"] == "HUMAN_CORRECTED_OCR_IN_REVIEW_LAYER":
            if not (row.get("corrected_text") or "").strip():
                continue
            p3_quality_corrected += 1
        p3_quality_valid += 1
    # P4 metrics are based only on attested ground truth; synthetic or machine
    # self-reference cannot increase the denominator.
    for row in p4:
        if not truth_is_reviewed(row):
            continue
        actual = normalized_for_metric(row.get("dataset_text") or "")
        ref = normalized_for_metric(row.get("reference_text") or "")
        if row["review_decision"] == "APPROVED_MATCH" and actual != ref:
            raise ValueError("FALSE_APPROVED_MATCH_IN_P4: " + row["block_id"])
        if row["review_decision"] == "APPROVED_CORRECTION" and actual == ref:
            raise ValueError("FALSE_CORRECTION_IN_P4: " + row["block_id"])
        if row["review_decision"] == "APPROVED_NON_TEXT_FALSE_POSITIVE" and (ref or not actual):
            raise ValueError("FALSE_NON_TEXT_FALSE_POSITIVE_IN_P4: " + row["block_id"])
    metric = reviewed_cer_wer(p4)
    verified_by_book = Counter((int(r["grade"]), int(r["volume"]))
                               for r in p4 if truth_is_reviewed(r))
    full_p2 = p2_valid == len(p2) and p2_rejected == 0
    full_p3 = (p3_valid == len(p3) and p3_semantic_pending == 0
               and p3_quality_valid == len(p3_quality))
    full_p4 = metric["reviewed_samples"] == len(p4)
    score_target = (metric["CER"] is not None and metric["WER"] is not None
                    and metric["CER"] <= .01 and metric["WER"] <= .02)
    no_unapplied = p2_corrected == 0 and p3_corrected == 0 and p3_quality_corrected == 0
    all_books_measured = len(verified_by_book) == 16 and min(verified_by_book.values(), default=0) >= 12
    gates = {
        "all_original_pdf_SHA_unchanged": not source_hash_errors,
        "p2_all_95_attested_against_original_PDF": full_p2,
        "p3_all_7562_and_20724_quality_independently_dispositioned": full_p3,
        "p4_all_192_have_independent_reference_text": full_p4,
        "p4_all_16_books_measured_with_12_samples": all_books_measured,
        "p4_CER_at_most_1_percent": metric["CER"] is not None and metric["CER"] <= .01,
        "p4_WER_at_most_2_percent": metric["WER"] is not None and metric["WER"] <= .02,
        "no_unpublished_ocr_corrections": no_unapplied,
    }
    return {
        "schema_version": 1,
        "status": "OCR_ACCEPTANCE_READY_FOR_OPERATOR_REVIEW" if all(gates.values())
                  else "OCR_ACCEPTANCE_BLOCKED_REVIEW_NOT_COMPLETE",
        "checks": gates,
        "p2": {
            "total_gold_anchors": len(p2), "human_verified": p2_valid,
            "confirmed_identical": p2_approved_match, "human_source_corrections": p2_corrected,
            "rejected": p2_rejected,
        },
        "p3": {
            "flagged_blocks": len(p3), "human_dispositioned": p3_valid,
            "ocr_corrections_not_published": p3_corrected,
            "semantic_classification_pending": p3_semantic_pending,
            "ocr_quality_flagged": len(p3_quality),
            "ocr_quality_human_dispositioned": p3_quality_valid,
            "ocr_quality_corrections_not_published": p3_quality_corrected,
        },
        "p4": metric,
        "quality_targets": {"CER_max": .01, "WER_max": .02},
        "no_automatic_gold_approval_or_production_write": True,
        "important": "Human reviewer attestation and original printed PDF inspection are required; OCR/canonical agreement alone is not independent ground truth.",
    }

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    report = evaluate()
    if args.write:
        atomic_json(OUTPUT / "acceptance_gate.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
