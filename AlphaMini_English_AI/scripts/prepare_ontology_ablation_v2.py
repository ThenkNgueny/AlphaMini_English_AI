"""Prepare an ontology before/after experiment; never mutate production or fake Gold.

A scientific comparison requires a human-reviewed Gold source lock, a second
ontology revision, an isolated RDF snapshot, and fully pinned test conditions.
The current command ONLY writes a release-gate/readiness plan.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

from scripts.prepare_gold_freeze_v2 import assess, GOLD, LOCK
from src.kb.source_coverage_v1 import build_source_coverage

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/reports/qa/ontology_ablation_readiness_v2.json"


def _sha(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def plan(*, before: Path, after: Path | None = None,
         gold_status: dict | None = None,
         frozen_gold: dict | None = None) -> dict:
    coverage = build_source_coverage()
    gold_gate = gold_status if gold_status is not None else assess(coverage=coverage)
    lock = frozen_gold
    if lock is None and LOCK.is_file():
        lock = json.loads(LOCK.read_text("utf8"))
    lock = lock or {}
    before_sha = _sha(before)
    after_sha = _sha(after) if after is not None else None
    gold_hash = _sha(GOLD)
    lock_valid = bool(
        gold_gate["status"] == "READY_FOR_HUMAN_ATTESTED_GOLD_FREEZE"
        and lock.get("gold_sha256") and gold_hash
        and lock["gold_sha256"] == gold_hash
        and lock.get("source_inventory_sha256") == coverage["inventory_sha256"]
        and lock.get("rubric_sha256") == _sha(ROOT / "scripts/competency_rubrics_v2.py")
        and lock.get("configured_grade_volume_policy_sha256") ==
            gold_gate.get("configured_grade_volume_policy_sha256")
    )
    checks = {
        "human_gold_frozen_and_unchanged": lock_valid,
        "both_ontology_versions_provided": bool(before_sha and after_sha),
        "ontology_versions_differ": bool(before_sha and after_sha and before_sha != after_sha),
        "source_inventory_pinned": bool(
            lock_valid and len(coverage["slots"]) >= coverage["total_registered_sources"]
        ),
        "shacl_contract_available": _sha(ROOT / "ontology/education_shapes.ttl") is not None,
        "configured_sha_registered_dataset_scope_complete": (
            coverage["unregistered_slots"] == 0 and
            coverage["complete_source_datasets"] == coverage["total_configured_slots"]
        ),
        # A live before/after proof cannot be inferred merely from knowing two TTL files.
        "isolated_before_and_after_graph_snapshots_verified": False,
        "human_gold_answer_and_citation_grader_approved": False,
    }
    blockers = [key for key, ok in checks.items() if not ok]
    return {
        "schema_version": 2,
        "status": "ONTOLOGY_ABLATION_BLOCKED" if blockers else "READY_FOR_CONTROLLED_ABLATION",
        "checks": checks, "blockers": blockers,
        "before_ontology": {"path": str(before), "sha256": before_sha},
        "after_ontology": {"path": str(after) if after else None, "sha256": after_sha},
        "gold_source_lock_path": str(LOCK),
        "gold_locked_sha256": gold_hash if lock_valid else None,
        "current_official_inventory_sha256": coverage["inventory_sha256"],
        "source_snapshot_sha256": hashlib.sha256(json.dumps(
            sorted((slot["source_sha256"], slot.get("dataset_sha256"))
                   for slot in coverage["slots"] if slot["registered"]),
            separators=(",", ":"), ensure_ascii=False).encode()).hexdigest(),
        "experiment_arms": [
            {"arm": mode, "kb_enabled": mode != "rag", "rag_enabled": mode != "kb",
             "ollama_enabled": False} for mode in ("kb", "rag", "hybrid")
        ],
        "experimental_design": (
            "Use the SAME 100% frozen Gold case IDs, PDF SHA inventory, Dataset JSON "
            "and RAG index revisions, deterministic LLM settings, scoring rubric, "
            "and independent answer+citation judges for before/after Ontology. "
            "Run isolated source-graph snapshots on one Fuseki server port 3030 "
            "in a non-primary test dataset; no production writes. Report macro "
            "and micro grade/CQ deltas, errors, abstentions, coverage, latency "
            "and hallucinated-claim counts. Require per-rule proof traces."
        ),
        "safe_until_ready": (
            "Only Silver machine-source-regression evaluations may run while human "
            "Gold or isolated source graph control is absent. This plan cannot "
            "assert an ontology reasoning improvement or promote new rules."
        ),
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--before", type=Path, default=ROOT / "ontology/education.ttl")
    p.add_argument("--after", type=Path, default=None)
    p.add_argument("--out", type=Path, default=OUT)
    args = p.parse_args()
    report = plan(before=args.before, after=args.after)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    temp = args.out.with_suffix(args.out.suffix + ".pending")
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", "utf8")
    os.replace(temp, args.out)
    print(json.dumps({"status": report["status"], "blockers": report["blockers"],
                      "before": report["before_ontology"], "after": report["after_ontology"],
                      "output": str(args.out)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
