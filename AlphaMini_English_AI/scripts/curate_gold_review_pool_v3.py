"""Curate a HUMAN-reviewable 200+ case pool from 288+64 source proposals.

No automatic approvals or changes to the original 288 questions. Select all
source-clean original cases, retain negative candidates explicitly for human
verification, and add source-backed supplemental candidates. Exclude suspicious
front matter and short/flagged positive OCR snippets. After individual original
PDF review, use review_qa_gold_v3 --path to approve cases; this is NOT Gold.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from scripts.semantic_acceptance_readiness_v3 import _gold_draft_audit
from src.ingestion.grade_collections import build_collections
from src.kb.incremental_v3 import file_sha256


def create(
    *,
    draft: Path = Path("data/reports/v3_qa_multi_intent_review_draft.json"),
    supplemental: Path = Path("data/reports/v3_qa_supplemental_64_review_draft_20261112.json"),
    flags_path: Path = Path("data/reports/gold_qa_288_pdf_review_batch_20261112.jsonl"),
    out: Path = Path("data/reports/v3_qa_curated_255_pending_human_review_20261112.json"),
) -> dict:
    if out.exists():
        raise FileExistsError("Curated review file already exists; never overwrite human reviewer work")
    a = json.loads(draft.read_text(encoding="utf-8"))
    b = json.loads(supplemental.read_text(encoding="utf-8"))
    if b["status"] != "SUPPLEMENTAL_DRAFT_NOT_GOLD":
        raise ValueError("Supplemental cases are not a draft")
    flags = {
        obj["qa_id"]: obj["issues_to_review"]
        for line in flags_path.open(encoding="utf-8")
        if (obj := json.loads(line))
    }
    if len(flags) != len(a["cases"]):
        raise ValueError("Stale QA triage: original draft mismatch")
    chosen = []
    dropped = Counter()
    for case in a["cases"]:
        if case["review_status"] == "APPROVED":
            raise ValueError("Use original human-reviewed draft, never silently transplant approvals")
        case_flags = flags.get(case["id"])
        if case_flags is None:
            raise ValueError("QA source triage missing case")
        if case["expected_empty"] is True:
            if set(case_flags) != {"VERIFY_NEGATIVE_QUESTION_BASIS"}:
                raise ValueError("Negative candidate has unexplained quality flags")
            chosen.append({**case, "curation": "PENDING_HUMAN_NEGATIVE_BASIS_REVIEW"})
        elif not case_flags:
            chosen.append({**case, "curation": "SOURCE_BLOCK_PLAUSIBLE_HUMAN_PDF_REVIEW"})
        else:
            for issue in case_flags:
                dropped[issue] += 1
    for c in b["cases"]:
        if c["review_status"] != "PENDING":
            raise ValueError("Supplemental draft has pre-approved case")
        chosen.append({**c, "curation": "SOURCE_BACKED_SUPPLEMENT_REQUIRES_HUMAN_PDF_REVIEW"})
    seen_ids = [c["id"] for c in chosen]
    seen_questions = [c["question"].casefold() for c in chosen]
    if len(seen_ids) != len(set(seen_ids)) or len(seen_questions) != len(set(seen_questions)):
        raise ValueError("Duplicate curated IDs or questions")
    count = Counter(c["language"] for c in chosen)
    sources = {c["source_sha256"] for c in chosen}
    negatives = sum(c["expected_empty"] for c in chosen)
    if len(chosen) < 200 or len(sources) != 8 or min(count["en"], count["vi"]) < 50 or negatives < 16:
        raise ValueError("Curated pool cannot meet the Gold QA breadth contract")
    report = _gold_draft_audit({"cases": chosen}, build_collections())
    if report["source_grounding_issues"]:
        raise ValueError("Invalid curated source evidence: " + repr(report["source_grounding_issues"][:4]))
    data = {
        "status": "DRAFT_NOT_GOLD_DO_NOT_ACCEPT",
        "case_count": len(chosen),
        "origin_288_sha256": file_sha256(draft),
        "supplemental_64_sha256": file_sha256(supplemental),
        "independent_gold_qa_approved": False,
        "human_approvals_created": 0,
        "negatives_require_independent_validation": True,
        "source_sha_inventory": sorted(sources),
        "cases": chosen,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    pending = out.with_suffix(".json.pending")
    pending.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pending.replace(out)
    return {
        "path": str(out),
        "case_count": len(chosen), "languages": dict(count),
        "negative_cases": negatives,
        "source_books": len(sources),
        "kept_original": len(chosen) - len(b["cases"]),
        "added_supplemental": len(b["cases"]),
        "excluded_original_quality_flags": dict(dropped),
        "sha256": file_sha256(out),
        "approved_by_automation": 0,
        "status": "PENDING_INDEPENDENT_PDF_REVIEW_NOT_GOLD",
    }


if __name__ == "__main__":
    print(json.dumps(create(), ensure_ascii=False))
