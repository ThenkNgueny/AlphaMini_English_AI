"""Generic bilingual Unit behavior across multiple grades/sources, no Unit answer fixture."""
from __future__ import annotations
import json
from pathlib import Path

import pytest

from src.question_answering import unit_language_auto_v3 as auto
from src.question_answering.unit_source_glossary_v2 import book_wordlist_meanings
from src.question_answering.unit_lexical_facets_v1 import unit_vocabulary_candidates
from src.question_answering.unit_language_validation_v1 import (
    accepted_ai_word_meaning, accepted_word_meaning,
)
from src.question_answering.unit_understanding_v1 import render_unit_profile_compact

PROFILES = Path("data/working/unit_profiles_v1")


def _profile(grade: int, volume: int = 1, unit: int = 1):
    for f in PROFILES.glob("*/unit-*.json"):
        p = json.loads(f.read_text("utf8"))
        if (p["grade"], p["volume"], p["unit"]) == (grade, volume, unit):
            return p
    raise AssertionError("Expected installed corpus volume")


@pytest.mark.parametrize("grade", [2, 4, 6, 7, 8, 9, 10, 11, 12])
def test_same_book_wordlist_meanings_generalize_across_grades(grade):
    p = _profile(grade)
    terms = unit_vocabulary_candidates(p, maximum=9)
    assert len(terms) >= 3
    results = book_wordlist_meanings(p, terms)
    assert len(results) >= 1, f"Wordlist alignment failed for grade {grade}"
    assert all(info["wordlist_source_sha256"] ==
               p["source_graph"].rsplit(":", 1)[-1] for info in results.values())
    for term in results.values():
        assert term["wordlist_page"] > 0
        assert term["wordlist_block"]
        assert term["status"] in {"unreviewed_wordlist_ocr",
                                  "model_visual_pdf_wordlist_not_gold"}


@pytest.mark.parametrize("grade", [2, 4, 6, 7, 8, 9, 10, 11, 12])
def test_generic_unit_renderer_retains_source_headwords_without_exposing_ocr_audit(grade):
    p = _profile(grade)
    text, evidence = render_unit_profile_compact(p, use_model=False)
    assert f"Unit {p['unit']}" in text and p["title"] in text
    assert "Từ vựng trong Unit" in text
    assert evidence
    # Internal source-review statuses must remain in the dataset/journal,
    # not in a student answer. Never silently publish broken Wordlist OCR
    # as a reliable Vietnamese gloss.
    for label in ("OCR Wordlist", "được AI đối chiếu", "chưa duyệt",
                  "chưa xác minh được nghĩa", "Dịch tham khảo"):
        assert label not in text
    assert any(f"**{t['word']}**" in text for t in
               unit_vocabulary_candidates(p, maximum=12))


def test_ocr_accents_can_be_restored_but_meaning_changes_rejected():
    assert accepted_word_meaning("vic nha", "việc nhà") == "việc nhà"
    assert accepted_word_meaning("truong noi tru", "trường nội trú") == "trường nội trú"
    assert accepted_word_meaning("trao doi", "thay đổi") is None
    assert accepted_word_meaning("thu bay", "thứ Sáu") is None
    assert accepted_ai_word_meaning("book", "quyển sách") == "quyển sách"
    assert accepted_ai_word_meaning("music", "music") is None


def _fake_profile(sha, fingerprint, unit, page):
    graph = "urn:alphamini:kb-v3:source:" + sha
    return {
        "source_graph": graph, "content_sha256": fingerprint,
        "grade": 8, "volume": 1, "unit": unit,
        "pdf_pages": {"start": page, "exclusive_end": page+3},
        "language_examples": [{
            "text": "They read books together.",
            "evidence": [{"graph": graph, "block": "dblock-s1", "page": page+1}],
        }],
    }


def test_auto_language_cache_dynamically_generates_per_unit_no_static_mapping(
        tmp_path, monkeypatch):
    monkeypatch.setattr(auto, "_ROOT", tmp_path)
    called = []

    def fake_llm(profile, words, sentences, *, enabled, wordlist_hints=None):
        called.append((profile["unit"], words, sentences, wordlist_hints))
        return {"words": {w.casefold(): {"meaning_vi": "quyển sách"}
                          for w in words},
                "sentences": {s: "Họ đọc sách cùng nhau." for s in sentences}}

    monkeypatch.setattr(auto, "optional_unit_language", fake_llm)
    sha = "a" * 64
    profile = _fake_profile(sha, "b"*64, 3, 22)
    terms = [{"word": "books", "source": {
        "graph": profile["source_graph"], "block": "dblock-w1", "page": 24
    }, "source_meaning_ocr": "quyen sach"}]
    examples = ["They read books together."]
    first = auto.unit_language_annotations(profile, terms, examples, use_model=True)
    assert first["words"]["books"]["meaning_vi"] == "quyển sách"
    assert first["sentences"][examples[0]] == "Họ đọc sách cùng nhau."
    assert called[0][0] == 3 and called[0][3] == {"books": "quyen sach"}

    cached = auto.unit_language_annotations(profile, terms, examples, use_model=False)
    assert cached == first
    assert len(called) == 1

    new_unit = _fake_profile(sha, "c"*64, 4, 28)
    new_terms = [{"word": "books", "source": {
        "graph": new_unit["source_graph"], "block": "dblock-w2", "page": 28
    }}]
    assert auto.unit_language_annotations(
        new_unit, new_terms, examples, use_model=False) == {
            "words": {}, "sentences": {}
        }
    changed = dict(profile, content_sha256="c"*64)
    assert auto.unit_language_annotations(
        changed, terms, examples, use_model=False) == {"words": {}, "sentences": {}}

    forged = [{**terms[0], "source": {**terms[0]["source"], "page": 600}}]
    assert auto.unit_language_annotations(profile, forged, [], use_model=False)["words"] == {}


def test_general_calendar_verifier_rejects_wrong_weekdays_in_any_unit():
    from src.question_answering.unit_language_validation_v1 import accepted_sentence_translation
    assert accepted_sentence_translation(
        "Trang: I'd love to go to your club this Sunday.",
        "Trang: Tôi rất muốn đến câu lạc bộ vào thứ Bảy sau.") is None
    assert accepted_sentence_translation(
        "Trang: I'd love to go to your club this Sunday.",
        "Trang: Tôi muốn tới câu lạc bộ của bạn vào Chủ Nhật.") is not None
    assert accepted_sentence_translation("I listen to music on Saturdays.",
                                         "Em nghe nhạc vào thứ Sáu.") is None
    assert accepted_sentence_translation("The second gift is mine.",
                                         "Món quà thứ hai là của tôi.") is not None


def test_model_change_invalidates_source_bound_suggestions(tmp_path, monkeypatch):
    monkeypatch.setattr(auto, "_ROOT", tmp_path)
    p = _fake_profile("d"*64, "e"*64, 5, 30)
    monkeypatch.setenv("ALPHAMINI_UNIT_LANGUAGE_MODEL", "model-small:1b")
    old = auto._identity(p)[0]
    monkeypatch.setenv("ALPHAMINI_UNIT_LANGUAGE_MODEL", "model-large:4b")
    new = auto._identity(p)[0]
    assert old != new


def test_no_wordlist_or_model_means_missing_not_invented():
    p = _profile(12, 1, 1)
    assert auto.unit_language_annotations(p, [], [], use_model=False) == {
        "words": {}, "sentences": {}
    }
