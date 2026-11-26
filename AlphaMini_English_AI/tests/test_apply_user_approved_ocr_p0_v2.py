"""Safety and correctness tests for CHAT-approved OCR P0 shadow remediations."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from scripts.apply_user_approved_ocr_p0_v2 import (
    ROOT,OUT,PROPOSALS,OFFICIAL,USER_AUTH,authorized_3,
    canonical_block_variants,stage,select_source_block,
)
from scripts.execute_ocr_gold_audit_v3 import load,sha_file


@pytest.fixture(scope="module")
def staged():
    return stage(approval=True)


def test_explicit_authorization_is_required():
    with pytest.raises(ValueError,match="APPROVAL_REQUIRED"):
        stage(approval=False)


def test_registered_exact_three_authorized_proposals():
    props=load(PROPOSALS)["proposals"]
    authorized_3(props)
    assert len(props)==3
    altered=copy.deepcopy(props)
    altered[0]["proposed_text"]="made-up spelling"
    with pytest.raises(ValueError,match="PROPOSAL_SCOPE_CHANGED"):
        authorized_3(altered)


def test_idempotent_staging_uses_locked_batch_not_duplicate(staged):
    original,path=staged
    again,p2=stage(approval=True)
    assert path==p2
    assert original==again
    assert original["approved_proposal_ids"]==[p["proposal_id"]
                   for p in load(PROPOSALS)["proposals"]]


def test_manifest_never_claims_independent_gold(staged):
    m,path=staged
    assert m["authorization_basis"]==USER_AUTH
    assert m["approval_scope"]==3
    assert m["num_ocr_text_corrections"]==1
    assert m["num_derived_unit_title_overlays"]==2
    assert m["production_canonical_or_dataset_changed"] is False
    assert m["human_Gold_approved_by_this_script"] is False
    assert m["independent_P4_ground_truth_exists"] is False
    assert m["production_fuseki_changed"] is False
    assert len(m["sources"])==3
    assert len(load(path/"unit_titles_overlay.json")["titles"])==2
    assert len(load(path/"ocr_text_corrections.json")["edits"])==1


def test_16_official_sources_pdf_hash_unchanged(staged):
    original=load(OFFICIAL)["sources"]
    assert len(original)==16
    for s in original:
        sha=s["source_sha256"]
        pdf=ROOT/"data/canonical"/("s-"+sha[:32])/"sources/original.pdf"
        assert sha_file(pdf)==sha


def test_grade9_shadow_akite_fixed_but_original_raw_provenance_kept(staged):
    manifest,dir=staged
    prop=next(p for p in load(PROPOSALS)["proposals"] if p["kind"]=="OCR_BLOCK_TEXT_SPACING_CORRECTION")
    book=next(s for s in manifest["sources"] if s["source_sha256"]==prop["source_sha256"])
    shadow=load(dir/book["shadow_dataset_file"])
    canonical=load(dir/book["shadow_canonical_file"])
    original=load(ROOT/"data/datasets"/book["dataset_id"]/"dataset.json")
    bid=prop["source_block_ids"][0]
    bc=select_source_block(shadow,prop["source_sha256"],prop["pdf_page"],bid)
    old=select_source_block(original,prop["source_sha256"],prop["pdf_page"],bid)
    assert old["normalized_text"]=="akite"
    assert bc["normalized_text"]=="a kite"
    assert bc["raw_text"]=="akite"
    assert bc["quality"]==old["quality"]
    assert bc["document_id"]==old["document_id"]
    assert bc["reading_order"]==old["reading_order"]
    assert bc["bbox"]==old["bbox"]
    assert bc["page_number"]==63
    assert all(c["normalized_text"]=="a kite" for c in
               canonical_block_variants(canonical,prop["source_sha256"],63,bid))
    assert all(c["raw_text"]=="akite" for c in
               canonical_block_variants(canonical,prop["source_sha256"],63,bid))


def test_title_reconstruction_keeps_three_sourceblocks_identical(staged):
    manifest,directory=staged
    titles=load(directory/"unit_titles_overlay.json")["titles"]
    assert {(r["grade"],r["volume"],r["pdf_page"],r["unit_number"])
            for r in titles}=={(4,1,70,10),(5,2,65,20)}
    for title in titles:
        assert title["title"]=="Our summer holidays"
        assert title["raw_fragments"]==["our summer",str(title["unit_number"]),"holidays"]
        book=next(r for r in manifest["sources"] if r["source_sha256"]==title["source_sha256"])
        shadow=load(directory/book["shadow_dataset_file"])
        original=load(ROOT/"data/datasets"/book["dataset_id"]/"dataset.json")
        for index,bid in enumerate(title["source_block_ids"]):
            now=select_source_block(shadow,title["source_sha256"],title["pdf_page"],bid)
            before=select_source_block(original,title["source_sha256"],title["pdf_page"],bid)
            assert now==before
            assert now["normalized_text"]==title["raw_fragments"][index]


def test_shadow_dataset_loader_and_counts(staged):
    from src.kb.dataset_loader import load_dataset
    manifest,dir=staged
    for book in manifest["sources"]:
        d,flat,report=load_dataset(dir/"datasets"/book["dataset_id"])
        assert d["source_sha256"]==book["source_sha256"]
        assert d["total_pages"]==book["total_pages"]
        assert d["total_blocks"]==book["total_blocks"]
        assert report.source_sha256==book["source_sha256"]
        assert len(flat)>0


def test_rejects_divergent_canonical_or_sourceblock():
    fake={"blocks":[{"block_id":"b","document_id":"a","page_number":1,
                     "normalized_text":"foo"}],
          "pages":[{"page_number":1,"blocks":[{"block_id":"b",
                    "document_id":"wrong","page_number":1,
                    "normalized_text":"foo"}]}]}
    with pytest.raises(ValueError,match="CANONICAL_SOURCE_ANCHOR"):
        canonical_block_variants(fake,"a",1,"b")


def test_shadow_files_cryptographically_attested(staged):
    m,d=staged
    for s in m["sources"]:
        assert sha_file(d/s["shadow_dataset_file"])==s["shadow_dataset_sha256"]
        assert sha_file(d/s["shadow_canonical_file"])==s["shadow_canonical_sha256"]
        sha=s["source_sha256"]
        assert sha_file(ROOT/"data/datasets"/s["dataset_id"]/"dataset.json")==s["original_dataset_sha256"]
        assert sha_file(ROOT/"data/canonical"/("s-"+sha[:32])/"canonical.json")==s["original_canonical_sha256"]
