"""Audit six locally unregistered volumes and rank OCR review around CQ evidence.

Read-only: never adjusts OCR, books, official manifest, or Fuseki.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

from scripts.competency_gold_v1 import CANDIDATES
from src.ingestion.grade_collections import grade_volume
from src.kb.source_coverage_v1 import build_source_coverage

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/reports/coverage/gold_ocr_source_backlog_v2.json"
QUEUE = ROOT / "data/qa_eval/gold_ocr_review_queue_v2.json"
PRIORITY_CQS = {"CQ10", "CQ11", "CQ12", "CQ13", "CQ16"}


def _write(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".pending")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    os.replace(tmp, path)


def inspect_sources(coverage: dict, available: list[Path]) -> list[dict]:
    identified: dict[tuple[int, int], list[Path]] = defaultdict(list)
    for source in available:
        if source.suffix.casefold() != ".pdf":
            continue
        key = grade_volume(source.name)
        if key is not None:
            identified[(int(key[0]), int(key[1]))].append(source)
    missing = []
    for slot in coverage["slots"]:
        if slot["registered"]:
            continue
        grade, volume = slot["grade"], slot["volume"]
        found = identified.get((grade, volume), [])
        missing.append({
            "grade": grade, "volume": volume,
            "registered": False,
            "verified_source_sha256": None,
            "candidate_local_paths": [str(p) for p in found],
            "status": ("PDF_FILE_FOUND_NEEDS_MANUAL_SHA_AND_METADATA_PRECHECK"
                       if found else "PDF_NOT_FOUND_IN_LOCAL_SOURCE_FOLDER"),
            "required_before_registration": [
                "Verify legitimate complete original PDF and publisher/volume identity",
                "Compute source PDF SHA-256 and printed page count",
                "Run isolated OCR extraction and preserve SourceBlock evidence",
                "Check page completeness, source identity, graph and SHACL",
                "Obtain explicit source review before altering official manifest",
            ],
        })
    return missing


def audit(coverage: dict, candidates: dict, *, source_folder: Path) -> tuple[dict, dict]:
    # Candidate identity only. Candidate presence never establishes content truth.
    anchors: dict[tuple[str, int, str], set[str]] = defaultdict(set)
    source_cqs: dict[tuple[str, int, str], set[str]] = defaultdict(set)
    for case in candidates["cases"]:
        for item in case.get("evidence") or []:
            key = (item["source_sha256"], int(item["page"]), item["block_id"])
            anchors[key].add(case["id"])
            source_cqs[key].add(case["cq_id"])
    findings: list[dict] = []
    page_review_flags: dict[tuple[str, int], int] = {}
    block_lookup: dict[tuple[str, int, str], dict] = {}
    flags_by_book: dict[str, int] = {}
    for slot in coverage["slots"]:
        if not slot["registered"]:
            continue
        sha = slot["source_sha256"]
        path = ROOT / "data/datasets" / slot["dataset_id"] / "dataset.json"
        dataset = json.loads(path.read_text(encoding="utf8"))
        if dataset.get("source_sha256") != sha:
            raise ValueError("SOURCE_SHA_MISMATCH:" + str(path))
        flagged = 0
        for page in dataset["pages"]:
            page_no = int(page["page_number"])
            count = 0
            for block in page.get("blocks", []):
                id_ = str(block["block_id"])
                block_lookup[(sha, page_no, id_)] = block
                if bool(block.get("needs_review")):
                    count += 1
            page_review_flags[(sha, page_no)] = count
            flagged += count
        flags_by_book[sha] = flagged
        if flagged != slot.get("ocr_review_flags"):
            raise ValueError("COVERAGE_OCR_REVIEW_COUNT_CHANGED:" + sha)
    for key in sorted(anchors):
        sha, page, block = key
        item = block_lookup.get(key)
        if item is None:
            raise ValueError("STALE_GOLD_CANDIDATE_SOURCEBLOCK:" + str(key))
        flagged = bool(item.get("needs_review"))
        page_flags = page_review_flags.get((sha, page), 0)
        cqs = sorted(source_cqs[key])
        high_risk = bool(set(cqs) & PRIORITY_CQS)
        # A review flag on the exact cited block matters more than an
        # unrelated flagged text line on its page.
        priority = 100 * int(flagged) + 40 * int(high_risk) + \
                   10 * int(page_flags > 0) + min(len(anchors[key]), 12)
        findings.append({
            "source_sha256": sha, "page": page, "block_id": block,
            "source_block_text_excerpt": str(
                item.get("normalized_text") or item.get("raw_text") or "")[:200],
            "needs_review": flagged,
            "source_page_flagged_block_count": page_flags,
            "targeted_cq_ids": cqs,
            "candidate_ids": sorted(anchors[key]),
            "review_priority": priority,
            "decision": "PENDING_ORIGINAL_PDF_HUMAN_REVIEW",
            "original_pdf_checked": False,
        })
    findings.sort(key=lambda r: (-r["review_priority"], r["source_sha256"],
                                 r["page"], r["block_id"]))
    files = sorted(source_folder.rglob("*.pdf")) if source_folder.exists() else []
    missing = inspect_sources(coverage, files)
    report = {
        "schema_version": 2,
        "status": ("SOURCE_GAPS_AND_OCR_REVIEW_PENDING" if missing else
                   "CONFIGURED_SOURCE_SCOPE_COMPLETE_OCR_REVIEW_PENDING"),
        "source_folder_checked": str(source_folder),
        "local_pdf_files_examined": len(files),
        "unregistered_volumes": missing,
        "missing_local_pdf_count": sum(
            r["status"] == "PDF_NOT_FOUND_IN_LOCAL_SOURCE_FOLDER" for r in missing),
        "registered_source_count": coverage["total_registered_sources"],
        "source_block_count": coverage["total_source_blocks"],
        "source_blocks_flagged_for_review": sum(flags_by_book.values()),
        "unique_cq_evidence_sourceblocks": len(findings),
        "cq_evidence_sourceblocks_flagged": sum(f["needs_review"] for f in findings),
        "cq_evidence_on_pages_with_review_flags": sum(
            f["source_page_flagged_block_count"] > 0 for f in findings),
        "source_block_status": (
            "Dataset OCR extraction and review flag do not constitute verified "
            "printed content or independently approved teaching answer."),
        "priority_policy": (
            "Direct needs_review evidence first, then cross-grade/ambiguity/"
            "multi-fact/citation cases, then neighboring OCR-risk pages."),
        "no_source_registration_performed": True,
        "no_auto_ocr_edits_or_gold_approvals": True,
    }
    queue = {
        "schema_version": 2, "status": "PENDING_HUMAN_OCR_AND_SOURCE_REVIEW",
        "registered_source_inventory_sha256": coverage["inventory_sha256"],
        "candidate_count": len(candidates["cases"]),
        "total_evidence_blocks": len(findings),
        "top_priority": findings[:120],
        "all_direct_flagged_candidate_evidence": [f for f in findings if f["needs_review"]],
        "review_instructions": (
            "Open original registered PDF and verify printed text/page/Unit, "
            "reconcile OCR in a reviewed staging layer, record human reviewer "
            "and never silently mutate the canonical Dataset or Gold signature."),
    }
    return report, queue


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source-folder", type=Path, default=ROOT.parent / "TaiLieu")
    p.add_argument("--write", action="store_true")
    args = p.parse_args()
    report, queue = audit(build_source_coverage(),
                          json.loads(CANDIDATES.read_text("utf8")),
                          source_folder=args.source_folder)
    if args.write:
        _write(OUT, report)
        _write(QUEUE, queue)
    print(json.dumps({"source_gap_report": str(OUT), "ocr_review_queue": str(QUEUE),
                      "written": args.write, **{
                          k: v for k, v in report.items()
                          if k in ("local_pdf_files_examined", "missing_local_pdf_count",
                                   "source_blocks_flagged_for_review",
                                   "unique_cq_evidence_sourceblocks",
                                   "cq_evidence_sourceblocks_flagged",
                                   "cq_evidence_on_pages_with_review_flags")
                      }}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
