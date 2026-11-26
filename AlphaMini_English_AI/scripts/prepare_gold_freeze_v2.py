"""Fail-closed Gold freeze gate and reproducible ontology A/B prerequisites.

--check only creates a machine-readable BLOCKED/READY readiness report.
--freeze writes a source-locked Gold file only when EVERY candidate has a
real independent original-PDF human approval. This code never self-approves.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from scripts.competency_gold_v1 import CANDIDATES, GOLD, CATALOG, compile_gold, source_issues
from src.kb.source_coverage_v1 import build_source_coverage
from src.ingestion.grade_collections import ALL_VOLUMES

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "data/reports/qa/gold_freeze_gate_v2.json"
LOCK = ROOT / "data/gold/competency_gold_source_lock_v2.json"
RUBRIC = ROOT / "scripts/competency_rubrics_v2.py"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _save(path: Path, item: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_suffix(path.suffix + ".pending")
    stage.write_text(json.dumps(item, ensure_ascii=False, indent=2) + "\n", "utf8")
    os.replace(stage, path)


def assess(*, coverage: dict | None = None, fixture: dict | None = None,
           cat: dict | None = None, verify_sources: bool = True) -> dict:
    coverage = coverage if coverage is not None else build_source_coverage()
    fixture = fixture if fixture is not None else json.loads(CANDIDATES.read_text("utf8"))
    cat = cat if cat is not None else json.loads(CATALOG.read_text("utf8"))
    cases = fixture.get("cases") or []
    grades = {c.get("grade") for c in cases}
    languages = {c.get("language") for c in cases}
    sources = {c["source_sha256"] for c in cases if c.get("source_sha256")}
    valid_sources = {slot["source_sha256"] for slot in coverage["slots"] if slot["registered"]}
    needed_natural_cqs = set(d["id"] for d in cat["definitions"]) - {"CQ14", "CQ15"}
    source_signatures = []
    pending = []
    for c in cases:
        approved = (
            c.get("review_status") == "APPROVED" and c.get("human_gold") is True
            and c.get("pdf_checked") is True and len(c.get("review_note") or "") >= 15
            and len(c.get("reviewer") or "") >= 3
            and c.get("reviewer", "").casefold() not in
            {"ai", "gpt", "llm", "auto", "automated", "machine", "generated", "test human"}
        )
        if not approved:
            pending.append(c.get("id"))
        if verify_sources:
            issues = source_issues(c)
            if issues:
                source_signatures.append({"id": c.get("id"), "issues": issues})
    present_cqs = {c["cq_id"] for c in cases}
    valid_source_datasets = all(
        slot["status"] == "SOURCE_DATASET_COMPLETE"
        for slot in coverage["slots"] if slot["registered"])
    checks = {
        "minimum_160_questions": len(cases) >= 160,
        "unique_question_ids": len({c.get("id") for c in cases}) == len(cases),
        "two_languages": languages == {"vi", "en"},
        "all_12_grades_present": grades == set(range(1, 13)),
        "registered_16_sha_sources": len(valid_sources) == 16 and sources == valid_sources,
        "natural_language_cq_types_covered": needed_natural_cqs.issubset(present_cqs),
        "registered_source_datasets_complete": valid_source_datasets,
        "source_manifest_revision_unchanged": (
            fixture.get("coverage_inventory_sha256") == coverage["inventory_sha256"]),
        "no_invalid_source_signatures": verify_sources and not source_signatures,
        "all_candidates_independently_reviewed": bool(cases) and not pending,
    }
    passed = all(checks.values())
    output = {
        "schema_version": 2,
        "status": "READY_FOR_HUMAN_ATTESTED_GOLD_FREEZE" if passed else "GOLD_FREEZE_BLOCKED",
        "checks": checks,
        "registered_source_count": len(valid_sources),
        "locally_unregistered_volume_count": coverage["unregistered_slots"],
        "frozen_scope_policy": "REGISTERED_SOURCE_PDFS_ONLY_NOT_ALL_TEXTBOOKS",
        "candidate_questions": len(cases),
        "human_approved": len(cases) - len(pending),
        "pending_count": len(pending),
        "pending_examples": pending[:24],
        "source_issue_count": len(source_signatures),
        "source_issue_examples": source_signatures[:10],
        "source_inventory_sha256": coverage["inventory_sha256"],
        "configured_grade_volume_policy_sha256": hashlib.sha256(json.dumps(
            sorted((int(g), list(v)) for g, v in ALL_VOLUMES.items()),
            separators=(",", ":")).encode("utf8")).hexdigest(),
        "candidate_fixture_file_sha256": _sha(CANDIDATES) if CANDIDATES.is_file() else None,
        "scoring_rubric_file_sha256": _sha(RUBRIC) if RUBRIC.is_file() else None,
        "reasoning_rules_eligible_for_publication": passed,
        "ontology_before_after_gold_evaluation_eligible": passed,
        "warning": (
            "Human review is attested by named reviewer and original PDF check; "
            "machine source hashing does not independently verify educational accuracy."
        ),
    }
    return output


def freeze(*, report: dict | None = None) -> dict:
    report = report or assess()
    if report["status"] != "READY_FOR_HUMAN_ATTESTED_GOLD_FREEZE":
        raise ValueError("GOLD_FREEZE_BLOCKED: independent PDF review/inventory gate not passed")
    result = compile_gold()
    manifest = {
        "schema_version": 2,
        "status": "HUMAN_ATTESTED_SOURCE_LOCKED_GOLD_NOT_AUTOGENERATED",
        "locked_at_utc": datetime.now(timezone.utc).isoformat(),
        "gold_path": str(GOLD.relative_to(ROOT)),
        "gold_sha256": _sha(GOLD),
        "gold_cases": result["gold_cases"],
        "candidate_fixture_sha256": report["candidate_fixture_file_sha256"],
        "source_inventory_sha256": report["source_inventory_sha256"],
        "configured_grade_volume_policy_sha256": report["configured_grade_volume_policy_sha256"],
        "rubric_sha256": report["scoring_rubric_file_sha256"],
        "ontology_sha256": _sha(ROOT / "ontology/education.ttl"),
        "shacl_sha256": _sha(ROOT / "ontology/education_shapes.ttl"),
        "original_pdf_review_attested": True,
        "independent_review_not_machine_inferred": True,
        "scope": report["frozen_scope_policy"],
    }
    _save(LOCK, manifest)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--freeze", action="store_true")
    args = parser.parse_args()
    report = assess()
    _save(REPORT, report)
    if args.freeze:
        try:
            value = freeze(report=report)
        except ValueError as exc:
            print(json.dumps({"status": report["status"], "error": str(exc),
                              "pending": report["pending_count"],
                              "report": str(REPORT)}, ensure_ascii=False, indent=2))
            return 2
    else:
        value = {
            "status": report["status"], "report": str(REPORT),
            "candidates": report["candidate_questions"],
            "pending": report["pending_count"],
            "human_approved": report["human_approved"],
            "source_issues": report["source_issue_count"],
            "ready_for_ontology_ablation": report["ontology_before_after_gold_evaluation_eligible"],
        }
    print(json.dumps(value, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
