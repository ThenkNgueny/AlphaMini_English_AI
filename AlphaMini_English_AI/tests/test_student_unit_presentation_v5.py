"""Reader mode: never publish OCR corruption or model-only 'translations'.

Uses exact original PDF SHA, wordlist row, page and image hash for visual
transcriptions. Test data are NOT promoted to independent human Gold.
"""
from __future__ import annotations

import json
from pathlib import Path
import re

import pytest

from src.question_answering import unit_student_presentation_v5 as student
from src.question_answering.unit_understanding_v1 import render_unit_profile_compact
from src.question_answering.unit_source_glossary_v2 import book_wordlist_meanings
from src.question_answering.unit_lexical_facets_v1 import unit_vocabulary_candidates

ROOT = Path(__file__).resolve().parents[1]
SHA = "9d116addc2d7f578142c1b8376879ee722fb8357be2e312a86c1ef0cb8b6aaff"
PROFILE = ROOT / "data/working/unit_profiles_v1" / SHA / "unit-03.json"


@pytest.fixture(scope="module")
def source_unit():
    profile = json.loads(PROFILE.read_text("utf8"))
    terms = unit_vocabulary_candidates(profile, maximum=12)
    source = book_wordlist_meanings(profile, terms)
    return profile, terms, source


def test_four_literally_printed_words_pinned_to_the_original_book_pdf(source_unit):
    profile, terms, glossary = source_unit
    reading = student.source_image_word_meanings(profile, terms, glossary)
    assert {word: v["meaning_vi"] for word, v in reading.items()} == {
        "friendly": "thân thiện",
        "helpful": "hay giúp đỡ, tốt bụng",
        "active": "nhanh nhẹn, năng động, hăng hái",
        "clever": "thông minh, lanh lợi",
    }
    assert all(x["source_sha256"] == SHA and x["machine_visual_not_gold"]
               for x in reading.values())


def test_source_graph_wrong_does_not_borrow_another_book_meaning(source_unit):
    profile, terms, source = source_unit
    changed = {**profile, "source_graph": "urn:alphamini:kb-v3:source:" + "0"*64}
    assert student.source_image_word_meanings(changed, terms, source) == {}


def test_mutated_source_gloss_does_not_get_verified_translation(source_unit):
    profile, terms, source = source_unit
    altered = {**source,
               "friendly": {**source["friendly"],
                            "meaning_vi": "tampered source OCR"}}
    assert "friendly" not in student.source_image_word_meanings(profile, terms, altered)


def test_faked_visual_image_digest_fails_closed(source_unit,monkeypatch):
    profile,terms,source=source_unit
    from copy import deepcopy
    ledger_path = ROOT / student.VISUAL_ROOT / (SHA + ".json")
    original=json.loads(ledger_path.read_text("utf8"))
    bad=deepcopy(original)
    bad["items"][0]["visual_evidence_sha256"] = "0"*64
    monkeypatch.setattr(student,"_read_checks",lambda *_:bad)
    checked=student.source_image_word_meanings(profile,terms,source)
    assert len(checked)==3


def test_unit_3_grade5_student_answer_is_clean_and_semantically_complete(source_unit):
    profile,_,_ = source_unit
    answer,_=render_unit_profile_compact(profile,use_model=False)
    assert "**friendly** — thân thiện" in answer
    assert "**helpful** — hay giúp đỡ, tốt bụng" in answer
    assert "**active** — nhanh nhẹn, năng động, hăng hái" in answer
    assert "**clever** — thông minh, lanh lợi" in answer
    assert "**school** — trường học" in answer
    assert "**emma**" not in answer.casefold()
    for bad in ("thân thin", "hay giúp d,", "nǎng döng", "lanh loi",
                "Dịch tham khảo", "chưa duyệt", "chưa xác minh",
                "OCR Wordlist", "AI đối chiếu", "chưa Gold"):
        assert bad.casefold() not in answer.casefold()
    assert "Cô ấy nhanh nhẹn và thân thiện." in answer
    assert "Cậu ấy hay giúp đỡ và thông minh." in answer
    assert "Tôi có một người bạn mới ở trường học." in answer
    assert "She's active and friendly." in answer
    assert "He's helpful and clever." in answer
    assert "I have a new friend at school." in answer
    assert "\\n" not in answer
    assert "*Nguồn: trang PDF 24–29" in answer


def test_no_unknown_or_stale_ocr_meaning_is_printed_as_a_fact():
    assert student.choose_student_gloss(
        reviewed=None,visual=None,curated=None,
        machine_visual=None,dictionary=None) is None
    assert student.meaningful_gloss("nǎng döng") is None
    assert student.meaningful_gloss("hay giúp d,") is None
    assert student.meaningful_gloss("chưa xác minh được nghĩa") is None


def test_compositional_sentence_refuses_to_guess_unknown_adjectives():
    assert student.compositional_sentence_translation(
        "She's unknown and friendly.", {"friendly": "thân thiện"}) is None
    assert student.compositional_sentence_translation(
        "She's active and friendly.", {
            "active": "năng động", "friendly": "thân thiện"
        }) == "Cô ấy năng động và thân thiện."



def test_student_renderer_does_not_launch_unused_ollama_suggestions(source_unit,monkeypatch):
    from src.question_answering import unit_language_auto_v3 as auto
    profile,_,_=source_unit
    monkeypatch.setattr(
        auto,"unit_language_annotations",
        lambda *a,**kw: (_ for _ in ()).throw(
            AssertionError("Unused Ollama must not be invoked by student QA")
        ),
    )
    answer,_=render_unit_profile_compact(profile,use_model=True)
    assert "**friendly** — thân thiện" in answer
    assert "Dịch tham khảo" not in answer

def test_all_student_answers_avoid_machine_audit_disclaimers_without_relabelling_gold():
    profiles = list((ROOT/"data/working/unit_profiles_v1").glob("*/unit-*.json"))
    assert len(profiles) == 170
    failures = []
    for path in profiles:
        profile=json.loads(path.read_text("utf8"))
        answer,_=render_unit_profile_compact(profile,use_model=False)
        forbidden = ("(OCR ", "(AI ", "chưa duyệt", "chưa xác minh được nghĩa",
                     "Dịch tham khảo", "chưa phải Gold", "còn thiếu đang chờ")
        bad=[text for text in forbidden if text.casefold() in answer.casefold()]
        if bad:failures.append((str(path),bad))
    assert not failures,failures[:6]
