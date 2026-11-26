"""Regression for OCR and missing-meaning source-correlated QA shadow v6."""
from __future__ import annotations
from copy import deepcopy
import json
from pathlib import Path

from scripts.repair_ocr_missing_glosses_v6 import build,OUT,REVIEW
from src.question_answering import unit_ocr_repair_overlay_v6 as overlay
from src.question_answering.unit_source_glossary_v2 import book_wordlist_meanings
from src.question_answering.unit_lexical_facets_v1 import unit_vocabulary_candidates
from src.question_answering.unit_understanding_v1 import render_unit_profile_compact

ROOT=Path(__file__).resolve().parents[1]


def _profile(grade,volume,unit):
    matches=[]
    for f in (ROOT/"data/working/unit_profiles_v1").glob(f"*/unit-{unit:02d}.json"):
        p=json.loads(f.read_text("utf8"))
        if (p["grade"],p["volume"],p["unit"])==(grade,volume,unit):
            matches.append(p)
    assert len(matches)==1
    return matches[0]


def _glosses(profile):
    selected=unit_vocabulary_candidates(profile,maximum=12)
    return selected,book_wordlist_meanings(profile,selected)


def test_reconciliation_covers_every_source_request_and_preserves_pending():
    data=json.loads(OUT.read_text("utf8"))
    review=json.loads(REVIEW.read_text("utf8"))
    assert data["human_gold"] is False
    assert data["production_modified"] is False
    assert data["official_original_pdfs_sha_verified"]==16
    assert data["source_request_count"]==767
    assert data["accepted_count"] + data["pending_count"] == 767
    assert data["accepted_count"]>=490
    assert data["by_kind"]["ocr_accepted"]>=480
    assert data["by_kind"]["missing_accepted"]>=10
    assert data["by_kind"]["ocr_pending"]>=1
    assert data["pending_count"]==len(review["pending"])
    assert all(row["human_gold"] is False
               and row["independent_human_approved"] is False
               and row["source_wordlist_evidence"] for row in data["items"])


def test_grade3_ocr_vocabulary_restored_on_any_unit_not_hardcoded():
    p=_profile(3,1,9)
    words,book=_glosses(p)
    repaired=overlay.repaired_word_meanings(p,words,book)
    assert repaired["blue"]["meaning_vi"]=="màu xanh da trời"
    assert repaired["colour"]["meaning_vi"]=="màu sắc"
    answer,_=render_unit_profile_compact(p,use_model=False)
    assert "**blue** — màu xanh da trời" in answer
    assert "**colour** — màu sắc" in answer
    assert "màu xanh da tri" not in answer


def test_grade8_ocr_glosses_are_read_without_technical_labels():
    p=_profile(8,1,4)
    words,book=_glosses(p)
    repaired=overlay.repaired_word_meanings(p,words,book)
    assert repaired["weave"]["meaning_vi"]=="dệt, đan, kết lại"
    answer,_=render_unit_profile_compact(p,use_model=False)
    assert "**weave** — dệt, đan, kết lại" in answer
    assert "chưa duyệt" not in answer
    assert "OCR Wordlist" not in answer


def test_one_crossbook_wordlist_does_not_poison_missing_polysemy():
    p=_profile(3,1,5)
    words,book=_glosses(p)
    assert "like" not in overlay.repaired_word_meanings(p,words,book)
    answer,_=render_unit_profile_compact(p,use_model=False)
    assert "**like** — giống như" not in answer


def test_repair_preserves_previously_reviewed_glosses():
    p=_profile(5,1,3)
    answer,_=render_unit_profile_compact(p,use_model=False)
    assert "**friendly** — thân thiện" in answer
    assert "**helpful** — hay giúp đỡ, tốt bụng" in answer
    assert "hay giúp d" not in answer


def test_forged_source_graph_or_block_cannot_import_meaning():
    p=_profile(3,1,9)
    words,book=_glosses(p)
    wrong={**p,"source_graph":"urn:alphamini:kb-v3:source:"+"f"*64}
    assert overlay.repaired_word_meanings(wrong,words,book)=={}
    changed=deepcopy(words)
    for word in changed:
        if word["word"].casefold()=="blue":
            word["source"]["block"]="fabricated-source-block"
    assert "blue" not in overlay.repaired_word_meanings(p,changed,book)


def test_stale_dataset_digest_blocks_claimed_wordlist_evidence(monkeypatch):
    p=_profile(3,1,9)
    words,book=_glosses(p)
    old=overlay._read
    def stale(path,size,mtime):
        grouped=deepcopy(old(path,size,mtime))
        for row in grouped[p["source_graph"].rsplit(":",1)[-1]]:
            if row["word"]=="blue":
                row["source_wordlist_evidence"][0]["dataset_sha256"]="0"*64
        return grouped
    monkeypatch.setattr(overlay,"_read",stale)
    assert "blue" not in overlay.repaired_word_meanings(p,words,book)


def test_rebuild_fingerprints_and_counts_are_reproducible_offline():
    old=json.loads(OUT.read_text("utf8"))
    new=build()
    assert new["accepted_count"]==old["accepted_count"]
    assert new["pending_count"]==old["pending_count"]
    assert [(x["request_id"],x["meaning_vi"]) for x in new["items"]]==[
        (x["request_id"],x["meaning_vi"]) for x in old["items"]
    ]
