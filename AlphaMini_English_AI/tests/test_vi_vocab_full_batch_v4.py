"""Full-batch 774 Vietnamese meaning suggestions: no model guess as Gold."""
from __future__ import annotations
from collections import Counter
import hashlib
import json
from pathlib import Path
import pytest

from scripts.batch_ocr_vi_enrichment_v4 import (
    INVENTORY, BASE, JOURNAL, load_results, _quality, build_inventory
)
from scripts.finalize_vi_vocab_enrichment_v4 import (
    finalize_one, source_image_model_checks
)
from src.question_answering.unit_source_glossary_v2 import book_wordlist_meanings
from src.question_answering.unit_lexical_facets_v1 import unit_vocabulary_candidates
from src.question_answering.unit_enrichment_overlay_v4 import source_bound_machine_meanings

ROOT=Path(__file__).resolve().parents[1]


def _inventory():
    return json.loads(INVENTORY.read_text("utf8"))


def _final():
    return json.loads((BASE/"finalized_results.json").read_text("utf8"))


def test_full_170_profile_inventory_564_and_210_not_fixed_textbook_answers():
    data=_inventory()
    assert data["profiles"]==170
    assert data["original_pdfs_sha_verified"]==16
    assert data["eligible_occurrences"]==774
    assert data["eligible_by_kind"]=={"ocr":564,"missing":210} or data["eligible_by_kind"]=={"missing":210,"ocr":564}
    assert data["deduplicated_requests"]==767
    assert data["excluded"]==[]
    assert {x["grade"] for x in data["items"]}==set(range(3,13)) | {1,4,5} or len({x["grade"] for x in data["items"]})>=8
    assert len(set(x["request_id"] for x in data["items"]))==767
    assert sum(len(x["occurrences"]) for x in data["items"])==774
    assert all(x["printed_pdf_sha_verified"] and x["source_block"] and x["source_page"]
               for x in data["items"])


def test_machine_really_attempted_every_unique_item():
    inv=_inventory()
    results=load_results()
    assert {x["request_id"] for x in inv["items"]}.issubset(results)
    assert len(results)==767
    assert all(results[x["request_id"]].get("model_attempted") for x in inv["items"])


def test_all_machine_proposals_are_preserved_and_not_gold():
    rows=_final()["results"]
    assert len(rows)==767
    assert all(x["human_gold"] is False for x in rows)
    assert all(x.get("independent_review_status")=="PENDING_INDEPENDENT_REVIEW"
               or x.get("review_status")=="PENDING_INDEPENDENT_HUMAN_REVIEW" for x in rows)
    status=Counter(x["decision"] for x in rows)
    assert status["UNCHANGED_OCR_NOT_RESTORED"]>=200
    assert status["REVIEW_REQUIRED_MODEL_ONLY_TRANSLATION"]>=80
    assert status["AI_VISUAL_PDF_WORDLIST_CHECKED_NOT_GOLD"]==8


def test_source_image_ledger_is_sha_pinned_and_not_independent_gold():
    items={x["request_id"]:x for x in _inventory()["items"]}
    verified=source_image_model_checks(items)
    assert len(verified)==8
    assert all(row["human_independent_gold"] is False
               and row["source_sha256"]==items[key]["source_sha256"]
               and row["source_block"]==items[key]["wordlist_block"]
               for key,row in verified.items())


def test_bad_ai_hallucination_is_not_auto_accepted_without_other_printed_source():
    item={"request_id":"a","kind":"missing","word":"seven",
          "source_sha256":"b"*64,"source_page":10,"source_block":"d1",
          "raw_meaning_ocr":""}
    model={"decision":"AI_TRANSLATION_UNVERIFIED",
           "model_draft":"lục bát","request_id":"a"}
    result=finalize_one(item,model,[])
    assert result["meaning_vi"]==""
    assert result["decision"]=="REVIEW_REQUIRED_MODEL_ONLY_TRANSLATION"


def test_same_ocr_echo_is_not_counted_as_a_correction():
    item={"request_id":"a","kind":"ocr","word":"touch","source_sha256":"b"*64,
          "source_page":10,"source_block":"d1","raw_meaning_ocr":"chm"}
    model={"decision":"AUTO_CANDIDATE_SOURCE_OCR_MATCH",
           "model_draft":"chm","request_id":"a"}
    result=finalize_one(item,model,[])
    assert result["meaning_vi"]==""
    assert result["decision"]=="UNCHANGED_OCR_NOT_RESTORED"


@pytest.mark.parametrize("word,expected",[
    ("protect","bảo vệ"),
    ("plaster","băng, gạc y tế"),
    ("rock","tảng đá, phiến đá"),
    ("private","riêng, tư"),
])
def test_image_inspected_meaning_is_exposed_only_to_anchored_unit(word,expected):
    inv=_inventory()
    item=next(x for x in inv["items"] if x["word"]==word and
              x["request_id"] in source_image_model_checks(
                  {i["request_id"]:i for i in inv["items"]}))
    p=next(json.loads(f.read_text("utf8"))
           for f in (ROOT/"data/working/unit_profiles_v1"/item["source_sha256"]).glob("unit-*.json")
           if json.loads(f.read_text("utf8"))["unit"]==item["unit"])
    selected=unit_vocabulary_candidates(p,maximum=35)
    book=book_wordlist_meanings(p,selected)
    results=source_bound_machine_meanings(p,selected,book)
    assert word in results
    assert results[word]["meaning_vi"]==expected
    assert results[word]["human_approved"] is False
    assert "chưa Gold" in results[word]["label"]


def test_machine_only_draft_cannot_be_published_as_lexical_gold():
    for bundle in (BASE/"books").glob("*.json"):
        d=json.loads(bundle.read_text("utf8"))
        assert d["status"]=="LLM_VI_LEXICAL_SHADOW_NOT_GOLD"
        assert all(x["human_gold"] is False and
                   x["decision"]=="AI_VISUAL_PDF_WORDLIST_CHECKED_NOT_GOLD"
                   for x in d["items"])
