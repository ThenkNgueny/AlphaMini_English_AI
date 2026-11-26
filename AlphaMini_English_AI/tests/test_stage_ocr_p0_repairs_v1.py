"""OCR P0 source-image evidence and safety-gated repair staging tests."""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import pytest

from scripts.execute_ocr_gold_audit_v3 import OUTPUT, ROOT, load, sha_file, sha_text
from scripts.prepare_ocr_p0_gold_visual_v1 import candidate_crops
from scripts.stage_p0_ocr_proposals_v1 import proposals
import scripts.stage_approved_ocr_p0_v1 as stage
from scripts.build_ocr_p0_repair_workbench_v1 import build


def p0():
    return load(OUTPUT / "p0_gold_35_visual_review_pack.json")


def repairs():
    return load(OUTPUT / "p0_machine_repair_proposals_v1.json")["proposals"]


def test_quality_and_content_flags_are_distinct_35_high_risk_gold():
    report = p0()
    assert report["status"] == "P0_MACHINE_VISUAL_REVIEW_PACK_PENDING_HUMAN_APPROVAL" or (
        report["status"] == "P0_MACHINE_VISUAL_REVIEW_PACK_PENDING_HUMAN_GOLD_APPROVAL"
    )
    assert report["all_gold_blocks"] == 95
    assert report["p0_distinct_gold_blocks"] == 35
    assert report["p0_breakdown"] == {"P0_OCR_QUALITY": 24, "P0_CONTENT": 11}
    assert report["human_approved"] == 0
    assert all((ROOT / row["pdf_source"]).is_file() for row in report["items"])
    assert all((ROOT / row["crop_image"]).is_file() for row in report["items"])


def test_three_model_source_proposals_not_human_approved():
    report = load(OUTPUT / "p0_machine_repair_proposals_v1.json")
    assert report["machine_candidate_count"] == 3
    assert report["human_approved"] == 0
    assert not report["corpus_or_fuseki_modified"]
    items = report["proposals"]
    assert {p["kind"] for p in items} == {
        "OCR_BLOCK_TEXT_SPACING_CORRECTION",
        "UNIT_TITLE_MULTIBLOCK_RECONSTRUCTION",
    }
    single = next(p for p in items if p["kind"]=="OCR_BLOCK_TEXT_SPACING_CORRECTION")
    assert (single["grade"],single["pdf_page"],single["before_text"],single["proposed_text"]) == (
        9,63,"akite","a kite"
    )
    for prop in items:
        assert not prop["approved"]
        assert not prop["applied_to_canonical_or_fuseki"]
        assert sha_file(ROOT / prop["pdf_path"]) == prop["source_sha256"]
        assert sha_file(ROOT / prop["pdf_image_path"]) == prop["pdf_image_sha256"]
        assert sha_file(ROOT / "data/datasets" / prop["dataset_id"] / "dataset.json") == (
            prop["dataset_snapshot_sha256"]
        )
        stage.exact_anchors(prop)


def test_no_manual_review_is_approved_by_default(monkeypatch,tmp_path):
    monkeypatch.setattr(stage,"TEMPLATE",tmp_path/"review.csv")
    monkeypatch.setattr(stage,"STAGED",tmp_path/"staging.json")
    monkeypatch.setattr(stage,"GATE",tmp_path/"gate.json")
    result=stage.execute()
    assert result["status"] == "REVIEW_PENDING_NO_APPROVED_CORRECTIONS"
    assert result["approved_p0_repairs_staged"] == 0
    assert result["pending_p0_repairs"] == 3
    assert load(stage.STAGED)["edits"] == []
    assert not result["human_gold_automatically_approved"]
    assert not result["production_dataset_or_fuseki_written"]


def fill_approval(path:Path, *, case_id:str, reviewer:str="Nguyen Reviewer",
                  source_text=None, proposed_text=None, review_date:str="2026-11-23"):
    with path.open(encoding="utf-8-sig",newline="") as f:
        rows=list(csv.DictReader(f)); columns=list(rows[0])
    target=next(r for r in rows if r["proposal_id"]==case_id)
    target["reviewer_name"]=reviewer
    target["reviewed_on"]=review_date
    target["review_note"]="Checked the printed source PDF page word by word, and confirmed exact text."
    target["pdf_sha_checked"]=target["pdf_printed_text_checked"]="true"
    target["pdf_layout_checked"]=target["independent_reviewer_attestation"]="true"
    target["decision"]=(
        "APPROVED_CORRECTION" if target["kind"]=="OCR_BLOCK_TEXT_SPACING_CORRECTION"
        else "APPROVED_RECONSTRUCTION"
    )
    target["reference_text_from_pdf"]=source_text if source_text is not None else target["proposed_text"]
    if proposed_text is not None:
        target["proposed_text"]=proposed_text
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=columns)
        w.writeheader();w.writerows(rows)


def test_tampered_reviewer_source_text_cannot_be_accepted(monkeypatch,tmp_path):
    monkeypatch.setattr(stage,"TEMPLATE",tmp_path/"review.csv")
    monkeypatch.setattr(stage,"STAGED",tmp_path/"staging.json")
    monkeypatch.setattr(stage,"GATE",tmp_path/"gate.json")
    stage.create_template(repairs())
    fill_approval(stage.TEMPLATE, case_id=repairs()[0]["proposal_id"],
                  proposed_text="a bicycle")
    with pytest.raises(ValueError,match="TAMPERED_PROPOSAL"):
        stage.execute()
    assert not stage.STAGED.exists()


def test_reviewer_cannot_approve_by_guess_or_ai_identity(monkeypatch,tmp_path):
    monkeypatch.setattr(stage,"TEMPLATE",tmp_path/"review.csv")
    monkeypatch.setattr(stage,"STAGED",tmp_path/"staging.json")
    monkeypatch.setattr(stage,"GATE",tmp_path/"gate.json")
    stage.create_template(repairs())
    fill_approval(stage.TEMPLATE, case_id=repairs()[0]["proposal_id"],reviewer="ChatGPT")
    with pytest.raises(ValueError,match="ATTESTATION"):
        stage.execute()
    fill_approval(stage.TEMPLATE, case_id=repairs()[0]["proposal_id"],
                  source_text="not the PDF original")
    with pytest.raises(ValueError,match="DOES_NOT_MATCH"):
        stage.execute()


def test_staged_approved_pdf_evidence_never_publishes(monkeypatch,tmp_path):
    monkeypatch.setattr(stage,"TEMPLATE",tmp_path/"review.csv")
    monkeypatch.setattr(stage,"STAGED",tmp_path/"staging.json")
    monkeypatch.setattr(stage,"GATE",tmp_path/"gate.json")
    stage.create_template(repairs())
    fill_approval(stage.TEMPLATE, case_id=repairs()[0]["proposal_id"])
    result=stage.execute()
    assert result["status"] == "STAGING_REVIEWED_NOT_PUBLISHED"
    assert result["approved_p0_repairs_staged"]==1
    assert result["pending_p0_repairs"]==2
    assert result["production_dataset_or_fuseki_written"] is False
    overlay=load(stage.STAGED)
    assert len(overlay["edits"])==1
    assert overlay["edits"][0]["proposed_text"]=="a kite"
    assert overlay["edits"][0]["status"]=="STAGING_ONLY_NOT_PUBLISHED_OR_GOLD_APPROVED"


def test_review_template_persists_existing_decisions(monkeypatch,tmp_path):
    monkeypatch.setattr(stage,"TEMPLATE",tmp_path/"review.csv")
    stage.create_template(repairs())
    before=stage.TEMPLATE.read_bytes()
    stage.create_template(repairs())
    assert before==stage.TEMPLATE.read_bytes()


def test_p0_review_workbench_is_standalone_and_has_exactly_three_cases():
    path=OUTPUT/"p0_repair_review_offline.html"
    page=path.read_text(encoding="utf8")
    assert page.count("<article data-id=")==3
    assert "p0_repair_human_review.csv" in page
    assert "source_sha256" in page
    assert 'target="_blank"' in page
    assert "localhost" in page  # text explicitly says no localhost needed
    assert "APPROVED_RECONSTRUCTION" in page
    assert "APPROVED_CORRECTION" in page
    assert "independent_reviewer_attestation" in page
    assert 'https://' not in page
    assert "proposed_text" in page


def test_ocr_review_gate_still_blocks_legacy_gold_and_production():
    gate=load(OUTPUT/"acceptance_gate.json")
    assert gate["status"]=="OCR_ACCEPTANCE_BLOCKED_REVIEW_NOT_COMPLETE"
    assert gate["p2"]["human_verified"] == 0
    assert gate["p4"]["CER"] is None
    assert gate["p4"]["WER"] is None
