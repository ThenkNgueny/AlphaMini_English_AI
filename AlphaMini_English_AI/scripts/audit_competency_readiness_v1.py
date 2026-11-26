"""Audit independent source/page/CQ/Gold coverage and prepare a reviewer queue.

No Fuseki writes, no invented Gold labels, and no inference of missing books.
Usage:
    .venv\\Scripts\\python.exe -m scripts.audit_competency_readiness_v1 --write
    .venv\\Scripts\\python.exe -m scripts.audit_competency_readiness_v1 --write --check-evidence
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

from scripts.competency_gold_v1 import CANDIDATES, CATALOG, source_issues
from src.kb.source_coverage_v1 import build_source_coverage

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "data/reports/qa/competency_readiness_v1.json"
REVIEW_QUEUE = ROOT / "data/qa_eval/competency_review_batch_v1.json"
SYSTEM_REPORT = ROOT / "data/reports/qa/competency_system_invariants_v1.json"
MIN_GOLD_CASES = 160


def _write(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_suffix(path.suffix + ".pending")
    stage.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", "utf-8")
    os.replace(stage, path)


def review_batch(fixture: dict, limit: int = 48) -> dict:
    """Select a reproducible, balanced initial human PDF review queue."""
    pending = [case for case in fixture["cases"]
               if case.get("review_status") != "APPROVED"]
    groups: dict[str, list[dict]] = defaultdict(list)
    for case in pending:
        groups[case["cq_id"]].append(case)
    # High-risk semantic cases first, then all remaining abilities.
    priorities = ("CQ11", "CQ12", "CQ13", "CQ10", "CQ16", "CQ07",
                  "CQ01", "CQ02", "CQ03", "CQ04", "CQ05", "CQ06",
                  "CQ08", "CQ09", "CQ14", "CQ15")
    selected: list[dict] = []
    round_num = 0
    while len(selected) < limit and any(groups.values()):
        added = False
        for category in priorities:
            if not groups[category] or len(selected) >= limit:
                continue
            rows = groups[category]
            # Alternate Vietnamese and English, and distribute grades.
            rows.sort(key=lambda c: (c["grade"], c["language"], c["id"]))
            index = round_num % len(rows)
            selected.append(rows.pop(index))
            added = True
        if not added:
            break
        round_num += 1
    return {
        "schema_version": 1,
        "status": "HUMAN_REVIEW_QUEUE_NOT_APPROVED_GOLD",
        "source_inventory": fixture["source_inventory"],
        "reviewed_cases": 0,
        "purpose": ("An independent teacher must verify original PDF, printed page, "
                    "content, expected answer and any cross-book ambiguity."),
        "cases": [{
            "id": c["id"], "cq_id": c["cq_id"], "question": c["question"],
            "language": c["language"], "grade": c["grade"], "volume": c["volume"],
            "expected_candidate_not_gold": c["expected"],
            "source_evidence": c["evidence"], "review_status": c["review_status"],
        } for c in selected],
    }


def audit(coverage: dict, catalog: dict, fixture: dict,
          *, check_evidence: bool = False,
          system_checks: dict | None = None) -> dict:
    """Distinct denominators: catalogue slots != registered PDF pages != Gold QA."""
    slots = coverage["slots"]
    cases = fixture["cases"]
    identifiers = [c["id"] for c in cases]
    if len(set(identifiers)) != len(identifiers):
        raise ValueError("DUPLICATE_CQ_CASE_ID")
    source_shas = {s["source_sha256"] for s in slots if s["registered"]}
    if set(fixture["source_inventory"]) != source_shas:
        raise ValueError("SOURCE_INVENTORY_MISMATCH")
    if fixture["coverage_inventory_sha256"] != coverage["inventory_sha256"]:
        raise ValueError("STALE_CQ_INVENTORY")
    official = [s for s in slots if s["registered"]]
    n_pages = sum(int(s["total_pages"]) for s in official)
    processed_pages = sum(int(s["processed_pages"]) for s in official)
    n_source_pages = sum(int(s["total_pages"]) for s in official
                         if s["status"] == "SOURCE_DATASET_COMPLETE")
    human_approved = [c for c in cases if c.get("review_status") == "APPROVED"
                      and c.get("human_gold") is True
                      and c.get("pdf_checked") is True
                      and c.get("reviewer")]
    if any(c.get("human_gold") is True and c not in human_approved for c in cases):
        raise ValueError("ILLEGAL_GOLD_STATE")
    categories = [d["id"] for d in catalog["definitions"]]
    by_cq = Counter(c["cq_id"] for c in cases)
    by_language = Counter(c["language"] for c in cases)
    missing = sorted(set(categories) - set(by_cq))
    missing_natural_language = sorted(set(missing) - {"CQ14", "CQ15"})
    system_checks = system_checks or {}
    fixture_hashes = system_checks.get("fixture_sha256") or {}
    source_tests_match = bool(fixture_hashes) and all(
        (ROOT / path).is_file() and
        hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == sha
        for path, sha in fixture_hashes.items()
    )
    tested_system = {
        cq for cq in ("CQ14", "CQ15")
        if system_checks.get("status") == "ISOLATED_CQ14_CQ15_PASS"
        and source_tests_match and
        system_checks.get("invariants", {}).get(cq, {}).get("status") ==
        "ISOLATED_SYSTEM_CONTRACT_PASS"
    }
    if set(missing) != set(catalog["uncovered_cq_ids"]):
        raise ValueError("CANDIDATE_COVERAGE_OUT_OF_SYNC")
    source_issue_count = None
    bad_evidence = []
    if check_evidence:
        for case in cases:
            defects = source_issues(case)
            if defects:
                bad_evidence.append({"id": case["id"], "issues": defects})
        source_issue_count = len(bad_evidence)
    grade_rows = []
    for grade in range(1, 13):
        group = [s for s in slots if s["grade"] == grade]
        grade_cases = [c for c in cases if c["grade"] == grade]
        grade_rows.append({
            "grade": grade,
            "configured_volume_slots": len(group),
            "registered_volumes": sum(s["registered"] for s in group),
            "missing_volume_numbers": [s["volume"] for s in group if not s["registered"]],
            "registered_pdf_pages": sum(int(s["total_pages"]) for s in group if s["registered"]),
            "ingested_pdf_pages": sum(int(s["processed_pages"]) for s in group if s["registered"]),
            "candidate_questions_scoped_to_grade": len(grade_cases),
            "human_reviewed_gold_questions": sum(c in human_approved for c in grade_cases),
        })
    ready = (len(human_approved) == len(cases)
             and len(cases) >= MIN_GOLD_CASES
             and not missing_natural_language
             and len(tested_system) == 2
             and check_evidence and not bad_evidence)
    return {
        "schema_version": 1,
        "status": "HUMAN_GOLD_AND_ABLATION_BLOCKED" if not ready else "GOLD_REVIEW_GATE_PASSED",
        "source_inventory_sha256": coverage["inventory_sha256"],
        "candidate_fixture_sha256": hashlib.sha256(
            json.dumps(fixture, ensure_ascii=False, sort_keys=True).encode("utf8")).hexdigest(),
        "data_coverage": {
            "locally_configured_grade_volume_slots": len(slots),
            "registered_source_pdfs": len(official),
            "configured_slot_registration_rate": len(official) / len(slots),
            "note": "Local ALL_VOLUMES is NOT a publisher-certified bibliography.",
            "registered_pdf_total_pages": n_pages,
            "registered_pdf_processed_pages": processed_pages,
            "registered_pdf_page_ingestion_rate": (processed_pages / n_pages if n_pages else None),
            "fully_ingested_registered_pdf_pages": n_source_pages,
            "extracted_source_blocks_not_semantically_verified": coverage["total_source_blocks"],
            "ocr_review_flags_not_certified": sum(s.get("ocr_review_flags") or 0 for s in official),
            "unregistered_grade_volume_slots": [
                {"grade": s["grade"], "volume": s["volume"]} for s in slots if not s["registered"]
            ],
        },
        "cq_coverage": {
            "competency_definitions": len(categories),
            "definitions_with_test_candidates": len(categories) - len(missing),
            "definition_candidate_coverage_rate": (len(categories) - len(missing)) / len(categories),
            "uncovered_cq_ids": missing,
            "cq14_cq15_status": (
                "ISOLATED_SYSTEM_INVARIANTS_TESTED_NOT_CHAT_GOLD"
                if len(tested_system) == 2 else "ISOLATED_SYSTEM_INVARIANT_TESTS_REQUIRED_NOT_CHAT_GOLD"),
            "system_cq_ids_tested_in_isolated_fixtures": sorted(tested_system),
            "definitions_with_machine_test_mechanism": len(categories) - len(
                set(missing) - tested_system),
            "system_test_report_fixtures_unchanged": source_tests_match,
            "candidate_questions": len(cases),
            "by_cq": dict(sorted(by_cq.items())),
            "by_language": dict(sorted(by_language.items())),
            "independently_reviewed_gold_questions": len(human_approved),
            "human_review_rate": len(human_approved) / len(cases) if cases else None,
            "machine_source_validation_performed": check_evidence,
            "machine_invalid_source_anchor_cases": source_issue_count,
            "source_issue_samples": bad_evidence[:20],
        },
        "grade_coverage": grade_rows,
        "release_gates": {
            "source_pages_complete_for_registered_pdfs": (
                len(official) > 0 and all(s["status"] == "SOURCE_DATASET_COMPLETE" for s in official)),
            "configured_source_scope_complete": len(official) == len(slots),
            "all_cq_definitions_have_natural_language_cases": not missing,
            "all_natural_language_cq_definitions_have_cases": not missing_natural_language,
            "cq14_cq15_isolated_contract_tests_passed": len(tested_system) == 2,
            "gold_frozen_and_independently_reviewed": ready,
            "objective_semantic_ontology_ablation_allowed": ready,
            "silver_machine_regression_allowed": (not bad_evidence if check_evidence else None),
        },
        "interpretation": (
            "Unregistered books are UNKNOWN, not empty. Full PDF page ingestion does not "
            "certify OCR or lexical semantics. SourceBlock checks are machine-only Silver; "
            "Gold accuracy and evidence of ontology benefit cannot be asserted until independent "
            "PDF review, fixed source inventory and matched-pair evaluation."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check-evidence", action="store_true")
    parser.add_argument("--batch-size", type=int, default=48)
    args = parser.parse_args()
    coverage = build_source_coverage()
    catalogue = json.loads(CATALOG.read_text("utf8"))
    candidates = json.loads(CANDIDATES.read_text("utf8"))
    system_checks = json.loads(SYSTEM_REPORT.read_text("utf8")) if SYSTEM_REPORT.is_file() else None
    result = audit(coverage, catalogue, candidates, check_evidence=args.check_evidence,
                   system_checks=system_checks)
    batch = review_batch(candidates, max(1, args.batch_size))
    if args.write:
        _write(REPORT, result)
        _write(REVIEW_QUEUE, batch)
    print(json.dumps({
        "report": str(REPORT), "review_queue": str(REVIEW_QUEUE),
        "written": args.write,
        "data_coverage": result["data_coverage"],
        "cq_coverage": {k: v for k, v in result["cq_coverage"].items()
                        if k not in ("by_cq", "source_issue_samples")},
        "release_gates": result["release_gates"],
        "review_batch_cases": len(batch["cases"]),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
