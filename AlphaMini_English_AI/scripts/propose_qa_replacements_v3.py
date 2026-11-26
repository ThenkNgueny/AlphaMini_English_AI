"""Source-cited supplementary QA drafts to replace low-quality review candidates.

These are NOT independent Gold. They are alternative PDF-page/SourceBlock
questions from the 8 registered Global Success PDFs, excluding original
front matter and very short OCR snippets. No existing QA draft is modified.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from src.ingestion.grade_collections import build_collections
from src.kb.incremental_v3 import file_sha256

BASE = Path("data/reports/v3_qa_multi_intent_review_draft.json")
OUT = Path("data/reports/v3_qa_supplemental_64_review_draft_20261112.json")
DATASET_ROOT = Path("data/datasets")
KINDS = frozenset({
    "vocabulary", "dialogue", "example_sentence",
    "sentence_pattern", "grammar", "exercise",
})


def produce(*, base: Path = BASE, out: Path = OUT,
            datasets_root: Path = DATASET_ROOT,
            per_source: int = 8) -> dict:
    if per_source <= 0:
        raise ValueError("per_source must be positive")
    existing = json.loads(base.read_text(encoding="utf-8"))
    already = {c["question"].casefold() for c in existing["cases"]}
    sources = build_collections(datasets_root=datasets_root)
    proposals = []
    by_source = {}
    for grade in sources["collections"]:
        for item in grade["children"]:
            if not item["physical_dataset_present"] or item["missing_pages"]:
                raise ValueError("Source PDF not fully processed")
            sha = item["source_sha256"]
            ds = item["dataset_id"]
            physical = datasets_root / ds / "dataset.json"
            raw = json.loads(physical.read_text(encoding="utf-8"))
            before_count = len(proposals)
            for page in sorted(raw["pages"], key=lambda x: x["page_number"]):
                number = int(page["page_number"])
                if number <= 6 or number > raw["total_pages"]:
                    continue
                candidates = [
                    b for b in page["blocks"]
                    if b.get("content_type") in KINDS
                    and b.get("needs_review") is not True
                    and 20 <= len((b.get("normalized_text") or "").strip()) <= 160
                ]
                if not candidates:
                    continue
                evidence = sorted(
                    candidates,
                    key=lambda b: (len(b["normalized_text"]), b["block_id"]),
                )[0]
                literal = evidence["normalized_text"].strip()
                if not literal:
                    continue
                page_hash = hashlib.sha256(json.dumps(
                    page, ensure_ascii=False, sort_keys=True,
                ).encode("utf-8")).hexdigest()
                for language in ("vi", "en"):
                    question = (
                        f"Nội dung trang {number} lớp {grade['grade']} tập {item['volume']} là gì?"
                        if language == "vi" else
                        f"What is on page {number} in grade {grade['grade']}, "
                        f"volume {item['volume']}?"
                    )
                    if question.casefold() in already:
                        continue
                    code = hashlib.sha256(
                        (sha + "|" + str(number) + "|" + evidence["block_id"] +
                         "|" + language).encode("utf-8")
                    ).hexdigest()[:16]
                    proposals.append({
                        "id": "qa-supp-" + code,
                        "question": question,
                        "intent": "GET_PAGE_CONTENT",
                        "language": language,
                        "grade": grade["grade"],
                        "volume": item["volume"],
                        "page": number,
                        "source_sha256": sha,
                        "dataset_id": ds,
                        "source_block_ids": [evidence["block_id"]],
                        "expected_text": [literal],
                        "page_sha256": page_hash,
                        "expected_empty": False,
                        "review_status": "PENDING",
                        "reviewer": "",
                        "review_note": "Source-backed replacement proposal; ORIGINAL PDF review required",
                        "proposal_only_not_gold": True,
                    })
                    already.add(question.casefold())
                    if len(proposals) - before_count >= per_source:
                        break
                if len(proposals) - before_count >= per_source:
                    break
            found = len(proposals) - before_count
            by_source[sha] = found
            if found != per_source:
                raise ValueError(f"Insufficient eligible source-backed pages for {sha}: {found}")
    # Verify candidate excerpts/page fingerprints against the exact eight
    # physical Dataset JSON files before emitting a reviewer-only pool.
    from scripts.semantic_acceptance_readiness_v3 import _gold_draft_audit
    checks = _gold_draft_audit({"cases": proposals}, sources)
    if checks["source_grounding_issues"] or checks["sources_represented"] != 8:
        raise ValueError("Supplemental QA evidence failed exact source validation")
    data = {
        "status": "SUPPLEMENTAL_DRAFT_NOT_GOLD",
        "independent_approvals": 0,
        "source_grounding_issues": len(checks["source_grounding_issues"]),
        "source_sha_inventory": sorted(by_source),
        "base_draft_sha256": file_sha256(base),
        "description": "Replacements to review; not merged into authoritative QA",
        "case_count": len(proposals),
        "cases": proposals,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    pending = out.with_suffix(".json.pending")
    pending.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    pending.replace(out)
    return {
        "candidate_count": len(proposals),
        "per_source": by_source,
        "path": str(out),
        "sha256": file_sha256(out),
        "independent_approvals": 0,
    }


if __name__ == "__main__":
    print(json.dumps(produce(), ensure_ascii=False))
