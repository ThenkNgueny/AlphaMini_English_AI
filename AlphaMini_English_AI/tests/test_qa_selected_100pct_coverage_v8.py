"""Regression of 100% QA-selected vocabulary *presence*, not Gold accuracy.

The 139 accepted model meanings remain explicitly unreviewed suggestions.
Source English and image headword corrections are SHA-pinned.
"""
from __future__ import annotations
from copy import deepcopy
import json
from pathlib import Path

from scripts.build_qa_selected_coverage_v8 import build,OUT
from src.question_answering.unit_understanding_v1 import render_unit_profile_compact
from src.question_answering.unit_lexical_facets_v1 import unit_vocabulary_candidates
from src.question_answering.unit_source_glossary_v2 import book_wordlist_meanings
from src.question_answering import unit_selected_gloss_final_v8 as overlay
from src.question_answering import unit_lexical_corroboration_v5 as core

ROOT=Path(__file__).resolve().parents[1]


def _profile(grade,volume,unit):
    found=[]
    for path in (ROOT/"data/working/unit_profiles_v1").glob(f"*/unit-{unit:02d}.json"):
        obj=json.loads(path.read_text("utf8"))
        if (obj["grade"],obj["volume"],obj["unit"])==(grade,volume,unit):
            found.append(obj)
    assert len(found)==1
    return found[0]


def _wordlist(profile):
    selected=unit_vocabulary_candidates(profile,maximum=12)
    return selected,book_wordlist_meanings(profile,selected)


def _answer(grade,volume,unit):
    text,_=render_unit_profile_compact(_profile(grade,volume,unit),use_model=False)
    return text


def test_139_model_proposals_have_current_source_and_zero_pending():
    data=json.loads(OUT.read_text("utf8"))
    assert data["status"]=="QA_SELECTED_GLOSS_COVERAGE_SOURCE_BOUNDED_MACHINE_ONLY"
    assert data["official_pdfs_sha_verified"]==16
    assert data["unit_profiles"]==170
    assert data["source_selected_missing_total"]==139
    assert data["model_candidates_validated"]==139
    assert data["pending_count"]==0
    assert data["human_gold"] is False and data["source_files_modified"] is False
    assert all(row["independent_human_gold"] is False
               and row["model_only"] is True
               and row["source_block"]
               and len(row["dataset_snapshot_sha256"])==64
               for row in data["items"])


def test_all_170_unit_selected_meanings_audit_now_fully_populated():
    audit=json.loads((ROOT/"data/reports/qa/student_unit_reader_cleanup_v5.json")
                     .read_text("utf8"))
    assert audit["profiles_checked"]==170
    assert audit["totals"]["words_with_meaning"]==1008
    assert audit["totals"]["english_only_words"]==0
    assert audit["forbidden_labels_found"]==0
    assert audit["human_gold_created"] is False


def test_real_ocr_headwords_corrected_against_pdf_image():
    for g,v,u,phrases in [
        (9,1,1,["**craft village** — làng nghề thủ công"]),
        (9,1,2,["**leftover** — thức ăn thừa","**liveable** — đáng sống"]),
        (9,1,3,["**appropriately** — một cách phù hợp"]),
        (9,1,4,["**fish and chips** — món cá và khoai tây chiên"]),
        (9,1,7,["**permission** — sự cho phép"]),
        (10,1,2,["**gratitude** — sự biết ơn, lòng biết ơn",
                 "**heavy lifting** — việc mang vác nặng"]),
        (12,1,1,["**attack** — cuộc tấn công, tấn công"]),
    ]:
        answer=_answer(g,v,u)
        for phrase in phrases:
            assert phrase in answer,(g,u,phrase)


def test_ambiguous_context_senses_not_overwritten_by_generic_wordlist():
    assert "**may** — có thể (xin phép)" in _answer(3,1,7)
    assert "**may** — có thể" in _answer(10,1,6)
    assert "**like** — thích" in _answer(3,1,5)
    assert "**last** — kéo dài" in _answer(6,2,8)
    assert "**green** — tên riêng trong tên phố Green" in _answer(4,2,11)
    assert "**green** — thân thiện với môi trường" in _answer(12,1,3)
    assert "**like** — giống như" not in _answer(3,1,5)


def test_legacy_upper_grade_missing_block_recovered_from_real_example():
    p=_profile(10,1,6)
    words,book=_wordlist(p)
    assert any(item["word"]=="equality" and not item["source"].get("block")
               for item in words)
    out=overlay.selected_source_bound_glosses(p,words,book)
    assert out["equality"]["meaning_vi"]=="sự bình đẳng"
    assert out["gender"]["meaning_vi"]=="giới tính"
    assert out["equality"]["source_block"]
    assert "**medical** — thuộc lĩnh vực khám chữa bệnh" in _answer(10,1,6)


def test_wordlist_outside_lesson_pages_is_valid_when_current_source_matches():
    p=_profile(6,1,3)
    words,book=_wordlist(p)
    out=overlay.selected_source_bound_glosses(p,words,book)
    assert out["cheek"]["meaning_vi"]=="má"
    assert out["funny"]["meaning_vi"]=="hài hước, buồn cười"
    assert "**slim** — mảnh mai" in _answer(6,1,3)


def test_name_in_teaching_sentence_has_contextual_title_not_fake_dictionary():
    answer=_answer(3,1,3)
    assert "**mr long** — thầy Long" in answer
    assert "**ms hoa** — cô Hoa" in answer
    assert "**ms hoa** — tôi" not in answer


def test_stale_source_sha_or_content_fingerprint_fails_closed():
    p=_profile(9,1,2)
    words,book=_wordlist(p)
    assert "lftver" in overlay.selected_source_bound_glosses(p,words,book)
    changed={**p,"source_graph":"urn:alphamini:kb-v3:source:"+"0"*64}
    assert overlay.selected_source_bound_glosses(changed,words,book)=={}
    changed={**p,"content_sha256":"0"*64}
    assert overlay.selected_source_bound_glosses(changed,words,book)=={}


def test_tampered_dataset_fingerprint_rejects_specific_gloss(monkeypatch):
    p=_profile(9,1,2)
    words,book=_wordlist(p)
    old=overlay._ledger
    def altered(*args):
        index=deepcopy(old(*args))
        sha=p["source_graph"]
        for key,entries in index.items():
            if key[0]==sha and key[-1]=="lftver":
                entries[0]["dataset_snapshot_sha256"]="0"*64
        return index
    monkeypatch.setattr(overlay,"_ledger",altered)
    assert "lftver" not in overlay.selected_source_bound_glosses(p,words,book)


def test_tampered_pdf_image_sha_rejects_spelling_correction(monkeypatch):
    p=_profile(9,1,2)
    words,book=_wordlist(p)
    original=core._digest
    def tampered(path,size,mtime):
        return "0"*64 if path.endswith(".png") else original(path,size,mtime)
    monkeypatch.setattr(core,"_digest",tampered)
    assert "lftver" not in overlay.selected_source_bound_glosses(p,words,book)


def test_new_ledger_rebuild_is_deterministic_for_source_and_glosses():
    old=json.loads(OUT.read_text("utf8"))
    new=build()
    assert new["model_candidates_validated"]==139
    assert [(e["word"],e["meaning_vi"],e["source_block"]) for e in old["items"]]==[
        (e["word"],e["meaning_vi"],e["source_block"]) for e in new["items"]]


def test_prior_reviewed_visual_glosses_remain_prioritized():
    answer=_answer(5,1,3)
    assert "**friendly** — thân thiện" in answer
    assert "**helpful** — hay giúp đỡ, tốt bụng" in answer
    assert "OCR Wordlist" not in answer
    assert "chưa duyệt" not in answer
