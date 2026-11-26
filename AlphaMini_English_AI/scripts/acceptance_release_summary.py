"""Read-only release checklist aggregating the three AlphaMini acceptance tasks.

This is an engineering readiness report, never a teacher-approved QA
accuracy or an automatic Fuseki production publish approval.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

from scripts.check_runtime_contract import check_contract
from scripts.qa_grade1_12_benchmark import (
    FIXTURE, REPORT as QA_REPORT, enrich_language_metrics, validate_fixture,
)
from scripts.acceptance_e2e_isolated import REPORT as E2E_REPORT

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/reports/acceptance/acceptance_release_summary.json"


def summarize() -> dict:
    config = check_contract()
    if not E2E_REPORT.is_file() or not QA_REPORT.is_file():
        raise FileNotFoundError("Missing E2E/QA report; run scripts/run_acceptance.ps1")
    e2e = json.loads(E2E_REPORT.read_text("utf8"))
    qa = json.loads(QA_REPORT.read_text("utf8"))
    fixture = json.loads(FIXTURE.read_text("utf8"))
    validate_fixture(fixture)
    qa = enrich_language_metrics(qa, fixture)
    # Generated QA reports are tied to the 110-case corpus and its case IDs.
    expected_ids = {row["id"] for row in fixture["cases"]}
    observed_ids = [row["id"] for row in qa.get("rows", [])]
    benchmark_complete = (
        len(observed_ids) == len(expected_ids)
        and set(observed_ids) == expected_ids
        and len(qa.get("grades_executed", [])) == 12
    )
    expected_gates = {
        "http_upload", "fresh_canonical_dataset", "rdf_shacl",
        "isolated_fuseki", "isolated_kb_qa", "rag_same_source",
        "http_chat_kb_rag",
    }
    e2e_ready = (
        e2e.get("status") == "PASS" and
        all(e2e.get("gates", {}).get(g, {}).get("status") == "PASS"
            for g in expected_gates)
    )
    report = {
        "schema_version": 1,
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "task1_config": {
            "status": config["status"], "runtime": config["runtime"],
        },
        "task2_isolated_e2e": {
            "status": "PASS" if e2e_ready else "FAILED",
            "report": str(E2E_REPORT.relative_to(ROOT)),
            "gates": {name: row.get("status")
                      for name, row in e2e.get("gates", {}).items()},
            "production_fuseki_modified": False,
        },
        "task3_qa_benchmark": {
            "status": "EXECUTED" if benchmark_complete else "INCOMPLETE",
            "fixture": str(FIXTURE.relative_to(ROOT)),
            "report": str(QA_REPORT.relative_to(ROOT)),
            "cases": len(observed_ids),
            "grades": qa.get("grades_executed"),
            "gold_status": "SILVER_NOT_TEACHER_APPROVED",
            "grounded_rate": qa.get("grounded_rate"),
            "mean_anchored_completeness": qa.get("mean_anchored_completeness"),
            "strict_anchored_success_rate": qa.get("strict_anchored_success_rate"),
            "human_gold_semantic_accuracy": None,
            "by_kind": qa.get("by_kind"),
            "by_language": qa.get("by_language"),
        },
        "engineering_tasks_implemented": bool(config["status"] == "PASS"
                                              and e2e_ready and benchmark_complete),
        "full_product_release_approved": False,
        "reasons_not_full_release": [
            "No independently teacher-approved Grade 1–12 GOLD answers for meaning, IPA, grammar",
            "Source-anchor metrics do not prove full semantic correctness",
            "QA benchmark still flags missing/ambiguous page, example and no-evidence responses",
            "Full repository test suite and fresh OCR of all 16 source PDFs not part of this run",
        ],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf8")
    return report


if __name__ == "__main__":
    result = summarize()
    print(json.dumps({
        "engineering_tasks_implemented": result["engineering_tasks_implemented"],
        "task1": result["task1_config"]["status"],
        "task2": result["task2_isolated_e2e"]["status"],
        "task3": result["task3_qa_benchmark"]["status"],
        "qa_cases": result["task3_qa_benchmark"]["cases"],
        "strict_anchored_success_rate": result["task3_qa_benchmark"]["strict_anchored_success_rate"],
        "full_product_release_approved": result["full_product_release_approved"],
        "report": str(OUT),
    }, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["engineering_tasks_implemented"] else 1)
