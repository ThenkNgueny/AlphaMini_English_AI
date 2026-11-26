"""Create small, deterministic, evidence-anchored OCR and WordSense review batches.

Read-only with respect to canonical/dataset/RDF/Fuseki and all existing reviews.
The output is a candidate queue, NOT a certified human review.
"""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path

OCR_INPUT = Path("data/reports/gs_6_12_ocr_audit/all_review_candidates.jsonl")
SENSE_INPUT = Path("data/reports/gs_1_12_pos_wordsense_evidence_review.json")
OUT = Path("data/reports/kb_review_batch_v1.json")


def build(ocr_path: Path = OCR_INPUT, sense_path: Path = SENSE_INPUT,
          output_path: Path = OUT, limit: int = 100) -> dict:
    if limit < 1:
        raise ValueError("limit must be positive")
    priority = {"critical": 0, "high": 1, "standard": 2, "low": 3}
    ocr_rows: list[dict] = []
    grade_counts: Counter = Counter()
    with ocr_path.open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("status") != "NEEDS_HUMAN_VERIFICATION":
                continue
            if not (row.get("source_sha256") and row.get("block_id") and row.get("page_number")):
                raise ValueError("OCR review item lacks source provenance")
            grade_counts[str(row["grade"])] += 1
            ocr_rows.append(row)

    # Distribute review cases across books: first take the strongest candidate
    # from each grade, then fill by the original priority and OCR confidence.
    ocr_rows.sort(key=lambda r: (
        priority.get(str(r.get("priority", "standard")).lower(), 4),
        float(r.get("confidence") if r.get("confidence") is not None else 1),
        int(r["grade"]), int(r["page_number"]), str(r["block_id"]),
    ))
    chosen: list[dict] = []
    seen_grades: set[int] = set()
    chosen_ids: set[tuple[str, str]] = set()
    for row in ocr_rows:
        grade = int(row["grade"])
        if grade not in seen_grades and len(chosen) < limit:
            chosen.append(row)
            seen_grades.add(grade)
            chosen_ids.add((row["source_sha256"], row["block_id"]))
    for row in ocr_rows:
        if len(chosen) >= limit:
            break
        identity = (row["source_sha256"], row["block_id"])
        if identity not in chosen_ids:
            chosen.append(row)
            chosen_ids.add(identity)

    senses = json.loads(sense_path.read_text(encoding="utf-8"))
    candidates = senses["candidates"]
    # Prefer actual printed glossary evidence and ambiguous multi-source forms.
    candidates = sorted(candidates, key=lambda item: (
        -int(item.get("glossary_source_rows") or 0),
        -int(item.get("different_source_pdfs") or 0),
        str(item.get("form") or ""),
    ))
    selected_senses = candidates[:limit]
    report = {
        "status": "CANDIDATES_ONLY_NOT_HUMAN_APPROVED",
        "source_reports": [str(ocr_path), str(sense_path)],
        "ocr_pending_total": len(ocr_rows),
        "ocr_by_grade": dict(sorted(grade_counts.items(), key=lambda kv: int(kv[0]))),
        "word_sense_pending_total": len(candidates),
        "ocr_review_batch": chosen,
        "word_sense_review_batch": selected_senses,
        "review_instructions": {
            "ocr": "Compare source_filename + page_number + bbox against the original PDF; record corrected text only after human verification.",
            "word_sense": "Check glossary proof/POS and context; do not automatically approve shared spelling as shared meaning.",
        },
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    pending = output_path.with_suffix(".pending")
    pending.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pending.replace(output_path)
    return report


if __name__ == "__main__":
    result = build()
    print("KB_REVIEW_BATCH", "OCR", len(result["ocr_review_batch"]),
          "/", result["ocr_pending_total"], "SENSE", len(result["word_sense_review_batch"]),
          "/", result["word_sense_pending_total"], "STATUS", result["status"])
