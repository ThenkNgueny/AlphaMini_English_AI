"""Lock a three-arm *Silver* source-contract benchmark, never a Gold claim.

KB-only, RAG-only and KB+RAG must have the same bilingual sample,
the same approved local source file inventory revision, same rubric code
and the same ontology. The Fuseki graph snapshot itself remains unverified:
this is observational machine testing, NOT a causal ontology A/B.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import Counter
from pathlib import Path

from scripts.competency_rubrics_v2 import RUBRIC_VERSION
from scripts.competency_gold_v1 import CANDIDATES
from src.kb.source_coverage_v1 import build_source_coverage
from src.ingestion.grade_collections import ALL_VOLUMES

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "data/reports/qa/competency_silver_three_arm_lock_v2.json"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(runs: dict[str, dict]) -> dict:
    required = {"kb", "rag", "hybrid"}
    if set(runs) != required:
        raise ValueError("THREE_ARMS_REQUIRED")
    fields = ("fixture_sha256", "coverage_inventory_sha256",
              "source_inventory", "ontology_sha256", "rubric_version",
              "rubric_code_sha256", "selected_cases_sha256",
              "local_source_dataset_snapshot_sha256", "sample_strategy",
              "configured_grade_volume_policy_sha256")
    for arm, run in runs.items():
        if (run.get("status") != "SILVER_MACHINE_ONLY_NOT_GOLD" or
                run.get("mode") != arm or run.get("ollama_enabled") is not False):
            raise ValueError("INVALID_RUN_ARM_OR_NOT_SILVER:" + arm)
        if run.get("sample_strategy") != "stratified_balanced":
            raise ValueError("BILINGUAL_MATCHED_SAMPLE_REQUIRED:" + arm)
    first = runs["kb"]
    for mode, run in runs.items():
        for key in fields:
            if not first.get(key) or first[key] != run.get(key):
                raise ValueError("INCONSISTENT_THREE_ARM_FIELD:" + mode + ":" + key)
        ca = [(c["id"], c["evidence_signature"]) for c in run["cases"]]
        cb = [(c["id"], c["evidence_signature"]) for c in first["cases"]]
        if ca != cb:
            raise ValueError("DIFFERENT_CASE_OR_SIGNATURE_ORDER:" + mode)
    inv = build_source_coverage()
    latest_source_snapshot = hashlib.sha256(json.dumps(
        sorted((r["source_sha256"], r["dataset_sha256"])
               for r in inv["slots"] if r["registered"]),
        separators=(",", ":")).encode()).hexdigest()
    if (first["fixture_sha256"] != sha(CANDIDATES) or
            first["coverage_inventory_sha256"] != inv["inventory_sha256"] or
            first["local_source_dataset_snapshot_sha256"] != latest_source_snapshot or
            first["rubric_version"] != RUBRIC_VERSION or
            first["rubric_code_sha256"] != sha(ROOT / "scripts/competency_rubrics_v2.py") or
            first["ontology_sha256"] != sha(ROOT / "ontology/education.ttl") or
            first["configured_grade_volume_policy_sha256"] !=
            hashlib.sha256(json.dumps(
                sorted((int(grade), list(volumes))
                       for grade, volumes in ALL_VOLUMES.items()),
                separators=(",", ":")).encode("utf8")).hexdigest()):
        raise ValueError("CURRENT_SOURCE_FIXTURE_OR_RUBRIC_NOT_IDENTICAL_TO_RUN")
    per_arm = {}
    for arm, report in runs.items():
        counts = Counter(r.get("verdict") for r in report["cases"])
        per_arm[arm] = {
            "n": report["executed"], "pass": counts["PASS"],
            "fail": counts["FAIL"], "unscorable": counts["UNSCORABLE"],
            "scorable_denominator": counts["PASS"] + counts["FAIL"],
            "silver_proxy_pass_rate": (
                counts["PASS"] / (counts["PASS"] + counts["FAIL"])
                if counts["PASS"] + counts["FAIL"] else None),
        }
    return {
        "schema_version": 2,
        "status": "OBSERVATIONAL_SOURCE_CONTRACT_SILVER_LOCKED_NOT_GOLD",
        "rubric_version": first["rubric_version"],
        "configured_grade_volume_policy_sha256": first["configured_grade_volume_policy_sha256"],
        "rubric_code_sha256": first["rubric_code_sha256"],
        "fixture_sha256": first["fixture_sha256"],
        "selected_cases_sha256": first["selected_cases_sha256"],
        "ontology_sha256_unchanged_across_arms": first["ontology_sha256"],
        "source_inventory_sha256": inv["inventory_sha256"],
        "local_source_dataset_snapshot_sha256": latest_source_snapshot,
        "sample_strategy": first["sample_strategy"],
        "selected_grades": sorted({c["grade"] for c in first["cases"]}),
        "sample_languages": dict(Counter(c["language"] for c in first["cases"])),
        "scores": per_arm,
        "human_approved_gold_cases": 0,
        "isolated_fuseki_graph_revision_verified": False,
        "original_pdf_ocr_semantic_validation": False,
        "ontology_effect_inferred": False,
        "scope": ("Identical bilingual source-reference Silver checks in one runtime. "
                  "Grades 7-12 are single-volume; Volume2 is outside the catalogue. No Gold "
                  "semantic accuracy and no causal effect of Ontology revisions."),
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--folder", type=Path, default=ROOT / "data/reports/qa")
    args = p.parse_args()
    reports = {}
    paths = {}
    for mode in ("kb", "rag", "hybrid"):
        path = args.folder / f"competency_v2_final_{mode}_28.json"
        if not path.is_file():
            raise SystemExit("MISSING_THREE_ARM_RUN:" + str(path))
        reports[mode] = json.loads(path.read_text("utf8"))
        paths[mode] = path
    report = check(reports)
    report["run_paths"] = {mode: str(p.relative_to(ROOT))
                           if p.is_relative_to(ROOT) else str(p)
                           for mode, p in paths.items()}
    report["run_file_sha256"] = {mode: sha(path) for mode, path in paths.items()}
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    temp = REPORT.with_suffix(REPORT.suffix + ".pending")
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", "utf8")
    os.replace(temp, REPORT)
    print(json.dumps({"status": report["status"], "scores": report["scores"],
                      "languages": report["sample_languages"],
                      "artifact": str(REPORT)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
