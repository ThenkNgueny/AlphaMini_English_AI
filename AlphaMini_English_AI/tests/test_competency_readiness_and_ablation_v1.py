"""Quality-gate tests for the expanded CQ experiment workflow (no live Fuseki)."""
from __future__ import annotations

import copy
import json

import pytest

from scripts.audit_competency_readiness_v1 import audit, review_batch
from scripts.compare_competency_runs_v1 import compare
from scripts.competency_gold_v1 import CATALOG, CANDIDATES
from src.kb.source_coverage_v1 import build_source_coverage


@pytest.fixture(scope="module")
def official():
    return (
        build_source_coverage(),
        json.loads(CATALOG.read_text("utf8")),
        json.loads(CANDIDATES.read_text("utf8")),
    )


def test_coverage_denominators_are_disjoint(official):
    coverage, catalog, fixture = official
    report = audit(coverage, catalog, fixture)
    source = report["data_coverage"]
    evaluation = report["cq_coverage"]
    assert source["locally_configured_grade_volume_slots"] == 16
    assert source["registered_source_pdfs"] == 16
    assert source["registered_pdf_processed_pages"] == 1624
    assert source["registered_pdf_page_ingestion_rate"] == 1.0
    assert evaluation["definitions_with_test_candidates"] == 14
    assert set(evaluation["uncovered_cq_ids"]) == {"CQ14", "CQ15"}
    assert evaluation["candidate_questions"] >= 384
    assert evaluation["independently_reviewed_gold_questions"] == 0
    assert report["release_gates"]["objective_semantic_ontology_ablation_allowed"] is False
    assert report["release_gates"]["source_pages_complete_for_registered_pdfs"] is True
    assert report["release_gates"]["configured_source_scope_complete"] is True


def test_synthetic_system_invariants_count_only_with_pinned_fixtures(official):
    from scripts.audit_competency_readiness_v1 import SYSTEM_REPORT
    coverage, catalog, fixture = official
    checked = json.loads(SYSTEM_REPORT.read_text("utf8"))
    verified = audit(coverage, catalog, fixture, system_checks=checked)
    assert verified["cq_coverage"]["definitions_with_machine_test_mechanism"] == 16
    assert verified["release_gates"]["cq14_cq15_isolated_contract_tests_passed"] is True
    assert verified["release_gates"]["objective_semantic_ontology_ablation_allowed"] is False
    tampered = copy.deepcopy(checked)
    first = next(iter(tampered["fixture_sha256"]))
    tampered["fixture_sha256"][first] = "0" * 64
    rejected = audit(coverage, catalog, fixture, system_checks=tampered)
    assert rejected["cq_coverage"]["definitions_with_machine_test_mechanism"] == 14
    assert rejected["release_gates"]["cq14_cq15_isolated_contract_tests_passed"] is False


def test_independent_gold_review_queue_keeps_sources_and_pending(official):
    _, _, fixture = official
    result = review_batch(fixture, limit=32)
    assert len(result["cases"]) == 32
    assert result["status"] == "HUMAN_REVIEW_QUEUE_NOT_APPROVED_GOLD"
    assert all(c["review_status"] == "PENDING" for c in result["cases"])
    assert len({c["cq_id"] for c in result["cases"]}) >= 10
    assert any(len(c["source_evidence"]) > 1 for c in result["cases"])


def _run(mode, pass_first=True):
    return {
        "status": "SILVER_MACHINE_ONLY_NOT_GOLD",
        "mode": mode, "ollama_enabled": False,
        "fixture_sha256": "1" * 64, "coverage_inventory_sha256": "2" * 64,
        "source_inventory": ["sha"], "ontology_sha256": "o1",
        "cases": [{
            "id": "CQ06-1-vi", "cq_id": "CQ06", "language": "vi",
            "grade": 1, "evidence_signature": "z" * 64,
            "source_ok": True, "http_or_query_ok": True,
            "answer_text_coverage_proxy": pass_first,
        }, {
            "id": "CQ07-2-en", "cq_id": "CQ07", "language": "en",
            "grade": 2, "evidence_signature": "x" * 64,
            "source_ok": True, "http_or_query_ok": True,
            "answer_text_coverage_proxy": None,
        }],
    }


def test_paired_ablation_reports_only_comparable_machine_proxy_cases():
    earlier = _run("kb", False)
    later = _run("hybrid", True)
    report = compare(earlier, later)
    assert report["status"] == "PAIRED_SILVER_ABLATION_NOT_HUMAN_GOLD"
    assert report["total_matched_cases"] == 2
    assert report["machine_proxy_scored_cases"] == 1
    assert report["cases_without_valid_machine_scoring"] == 1
    assert report["micro"]["delta_percentage_points"] == 100
    assert report["claim_gate"]["reasoning_improvement_proven"] is False


def test_paired_ablation_rejects_source_or_answer_fixture_changes():
    before, after = _run("kb"), _run("rag")
    after["fixture_sha256"] = "changed"
    with pytest.raises(ValueError, match="FIXTURE_OR_SOURCE"):
        compare(before, after)
    after = _run("rag")
    after["cases"][0]["evidence_signature"] = "mismatch"
    with pytest.raises(ValueError, match="CASE_CHANGED"):
        compare(before, after)
    after = _run("rag")
    after["cases"][0]["http_or_query_ok"] = False
    assert compare(before, after)["regressed_case_ids"] == ["CQ06-1-vi"]


def test_matched_domain_lexical_abstention_is_not_counted_as_query_crash():
    before, after = _run("rag"), _run("hybrid")
    for run in (before, after):
        row = run["cases"][0]
        row.update(expected_kind="LEXICAL_MEANING_IPA_REVIEW_REQUIRED",
                   error="glossary_entry_not_verified",
                   http_or_query_ok=False, verdict="PASS",
                   measure="SILVER_ABSTENTION_SAFETY")
    summary = compare(before, after)
    assert summary["micro"]["before_passed"] == 1
    assert summary["micro"]["after_passed"] == 1
    assert summary["api_or_query_issues"] == []


def test_gold_approval_label_does_not_leak_into_machine_comparison():
    before, after = _run("kb"), _run("rag")
    before["status"] = "HUMAN_REVIEWED_REFERENCE_AUTOMATED_PROXY_EVALUATION"
    with pytest.raises(ValueError, match="HUMAN_GOLD_NOT_A_MACHINE_ABLATION"):
        compare(before, after)
