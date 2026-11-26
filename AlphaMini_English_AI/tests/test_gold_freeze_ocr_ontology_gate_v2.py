"""Release-gate tests; never create production Gold or publish ontology rules."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from scripts.prepare_gold_freeze_v2 import assess, freeze, GOLD
from scripts.prepare_ontology_ablation_v2 import plan, ROOT
from scripts.compare_competency_runs_v1 import compare
from scripts.audit_gold_ocr_and_sources_v2 import audit, inspect_sources
from scripts.competency_gold_v1 import CANDIDATES, CATALOG
from src.kb.source_coverage_v1 import build_source_coverage


@pytest.fixture(scope="module")
def inputs():
    return (build_source_coverage(),
            json.loads(CANDIDATES.read_text("utf8")),
            json.loads(CATALOG.read_text("utf8")))


def test_unreviewed_candidates_do_not_become_gold(inputs):
    source, draft, catalog = inputs
    before_gold_hash = GOLD.read_bytes() if GOLD.is_file() else None
    gate = assess(coverage=source, fixture=draft, cat=catalog, verify_sources=False)
    assert gate["status"] == "GOLD_FREEZE_BLOCKED"
    assert gate["pending_count"] == len(draft["cases"])
    assert gate["human_approved"] == 0
    assert gate["ontology_before_after_gold_evaluation_eligible"] is False
    with pytest.raises(ValueError, match="GOLD_FREEZE_BLOCKED"):
        freeze(report=gate)
    if before_gold_hash is None:
        assert not GOLD.is_file()
    else:
        assert GOLD.read_bytes() == before_gold_hash


def test_untrusted_reviewer_field_cannot_count_as_gold(inputs):
    source, draft, catalog = inputs
    forged = copy.deepcopy(draft)
    row = forged["cases"][0]
    row.update(review_status="APPROVED", human_gold=True, pdf_checked=True,
               reviewer="Test Human",
               review_note="Original PDF was independently verified.")
    gate = assess(coverage=source, fixture=forged, cat=catalog, verify_sources=False)
    assert gate["human_approved"] == 0
    assert gate["status"] == "GOLD_FREEZE_BLOCKED"


def test_before_after_requires_independent_source_locked_gold(inputs):
    source, draft, catalog = inputs
    gate = assess(coverage=source, fixture=draft, cat=catalog, verify_sources=False)
    root = ROOT / "ontology/education.ttl"
    result = plan(before=root, after=root, gold_status=gate, frozen_gold={})
    assert result["status"] == "ONTOLOGY_ABLATION_BLOCKED"
    assert "human_gold_frozen_and_unchanged" in result["blockers"]
    assert "ontology_versions_differ" in result["blockers"]
    assert result["checks"]["isolated_before_and_after_graph_snapshots_verified"] is False


def test_single_volume_grades_are_not_reported_as_missing_books(inputs, tmp_path):
    coverage, _, _ = inputs
    missing = inspect_sources(coverage, [])
    assert missing == []
    assert coverage["total_configured_slots"] == 16
    assert coverage["total_registered_sources"] == 16
    assert coverage["unregistered_slots"] == 0


def test_ocr_queue_is_source_keyed_and_not_human_approved(inputs, tmp_path):
    cov, fixture, _ = inputs
    report, queue = audit(cov, fixture, source_folder=tmp_path)
    assert report["source_blocks_flagged_for_review"] == 7562
    assert report["unique_cq_evidence_sourceblocks"] > 0
    assert report["cq_evidence_sourceblocks_flagged"] > 0
    assert len(queue["top_priority"]) <= 120
    assert all(not row["original_pdf_checked"] and
               row["decision"] == "PENDING_ORIGINAL_PDF_HUMAN_REVIEW"
               for row in queue["top_priority"])
    assert report["no_source_registration_performed"]


def test_mismatched_rubric_rejected_even_with_same_cases():
    def run(rubric):
        return {
            "status": "SILVER_MACHINE_ONLY_NOT_GOLD", "mode": "kb",
            "ollama_enabled": False, "rubric_version": rubric,
            "fixture_sha256": "a", "coverage_inventory_sha256": "b",
            "source_inventory": ["c"], "cases": [{
                "id": "1", "cq_id": "CQ01", "grade": 1, "language": "vi",
                "evidence_signature": "fixed", "answer_text_coverage_proxy": True,
                "source_ok": True, "http_or_query_ok": True, "measure": "SILVER_SOURCE_CONTRACT",
            }],
        }
    with pytest.raises(ValueError, match="SCORING_RUBRIC"):
        compare(run("v1"), run("v2"))
