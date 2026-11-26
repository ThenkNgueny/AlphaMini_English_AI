"""Gold candidates are never auto-approved. Only registered sources count."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from scripts import competency_gold_v1 as cq


@pytest.fixture(scope="module")
def draft():
    return cq.build_candidates()


def test_competency_catalogue_contains_16_explicit_definitions(draft):
    definitions = draft["competency_definitions"]
    assert len(definitions) == 16
    assert {x["id"] for x in definitions} == {
        f"CQ{i:02d}" for i in range(1, 17)
    }
    assert draft["gold_status"] == "NOT_GOLD"
    assert all(x["human_gold_required"] for x in definitions)


def test_generated_qa_source_locked_bilingual_and_not_gold(draft):
    cases = draft["cases"]
    assert len(cases) >= 160
    assert len({c["id"] for c in cases}) == len(cases)
    assert {c["language"] for c in cases} == {"vi", "en"}
    assert len({c["source_sha256"] for c in cases
                if c["source_sha256"]}) == 16
    assert all(c["review_status"] == "PENDING"
               and not c["pdf_checked"] and not c["human_gold"]
               and not c["reviewer"] for c in cases)
    assert all(cq.source_issues(c) == [] for c in cases)
    assert len([c for c in cases if c["cq_id"] == "CQ08"]) >= 16


def test_source_content_tampering_invalidates_evidence(draft):
    case = next(c for c in draft["cases"] if c["evidence"])
    edited = copy.deepcopy(case)
    edited["evidence"][0]["source_text"] += " fake"
    assert "CANDIDATE_SIGNATURE_CHANGED" in cq.source_issues(edited)
    assert "STALE_OR_INVENTED_SOURCE_BLOCK" in cq.source_issues(edited)
    edited2 = copy.deepcopy(case)
    edited2["evidence"][0]["page_sha256"] = "0" * 64
    edited2["evidence_signature"] = cq._case_signature(edited2)
    assert "STALE_PAGE_EVIDENCE" in cq.source_issues(edited2)


def test_single_volume_grades_reject_nonexistent_volume_two(draft):
    cases = [c for c in draft["cases"] if c["cq_id"] == "CQ09"]
    assert len(cases) == 12
    assert {c["grade"] for c in cases} == set(range(7, 13))
    assert all(c["volume"] == 2
               and c["scope_kind"] == "outside_configured_volume"
               and c["source_sha256"] is None and not c["evidence"]
               and c["expected"]["status"] == "OUTSIDE_CONFIGURED_VOLUMES"
               and cq.source_issues(c) == []
               for c in cases)


def test_gold_compilation_refuses_all_unreviewed_cases(tmp_path, draft):
    src = tmp_path / "candidates.json"
    output = tmp_path / "fake_gold.json"
    src.write_text(json.dumps(draft, ensure_ascii=False), encoding="utf8")
    with pytest.raises(ValueError, match="Gold is blocked"):
        cq.compile_gold(src, out=output)
    assert not output.exists()


def test_approval_requires_explicit_person_and_original_pdf_review(tmp_path, draft):
    src = tmp_path / "candidates.json"
    src.write_text(json.dumps(draft, ensure_ascii=False), encoding="utf8")
    case = draft["cases"][0]
    with pytest.raises(ValueError, match="Named independent"):
        cq.approve(case["id"], reviewer="AI",
                   note="No original PDF was checked",
                   pdf_checked=True, path=src)
    with pytest.raises(ValueError, match="Named independent"):
        cq.approve(case["id"], reviewer="Test Human",
                   note="Reviewed original source page and text",
                   pdf_checked=False, path=src)
    assert json.loads(src.read_text("utf8"))["cases"][0]["review_status"] == "PENDING"
    # This test explicitly simulates a reviewer in a temporary fixture only.
    # It does NOT create or approve any production answer.
    simulated = cq.approve(case["id"], reviewer="Test Human",
        note="Original PDF page and exact text were independently checked",
        pdf_checked=True, path=src)
    assert simulated["approved_id"] == case["id"]
    changed = json.loads(src.read_text("utf8"))
    assert changed["cases"][0]["review_status"] == "APPROVED"
    assert all(c["review_status"] == "PENDING" for c in changed["cases"][1:])
    assert all(c["review_status"] == "PENDING" for c in draft["cases"])


def test_machine_eval_never_claims_human_gold(tmp_path, draft):
    f = tmp_path / "unreviewed.json"
    f.write_text(json.dumps(draft, ensure_ascii=False), encoding="utf8")
    # Avoid running Fuseki in this unit test; caller must use the real CLI.
    assert draft["gold_status"] == "NOT_GOLD"
    with pytest.raises(ValueError, match="Only independently"):
        cq.evaluate(f, gold=True, limit=1)


def test_generate_catalog_and_preserve_strict_schema():
    assert cq.CANDIDATES.is_file()
    assert cq.CATALOG.is_file()
    doc = json.loads(cq.CATALOG.read_text(encoding="utf8"))
    assert doc["status"] == "COMPETENCY_CATALOGUE_WITH_PENDING_GOLD"
    assert set(doc["uncovered_cq_ids"]) == {"CQ14", "CQ15"}
    # CQ14/15 are mutating pipeline/system integrity requirements, not
    # chat QA; test them on a synthetic isolated dataset, never production.
    for cq_id in ("CQ07", "CQ10", "CQ11", "CQ12", "CQ13", "CQ16"):
        assert doc["candidate_counts"].get(cq_id, 0) > 0


def test_cross_grade_candidate_keeps_both_provenance_anchors(draft):
    multi = [c for c in draft["cases"] if c["scope_kind"] == "multiple_registered_books"]
    assert multi
    for case in multi:
        assert len(case["evidence"]) >= 2
        assert len({a["source_sha256"] for a in case["evidence"]}) >= 2
        assert case["review_status"] == "PENDING"
        assert cq.source_issues(case) == []
    tampered = copy.deepcopy(multi[0])
    tampered["evidence"][1]["page_sha256"] = "0" * 64
    tampered["evidence_signature"] = cq._case_signature(tampered)
    assert "STALE_PAGE_EVIDENCE" in cq.source_issues(tampered)
