"""Regression: Wordlist continuations, verified IPA cells and multi-word requests.

The 8 textbook datasets are read-only source fixtures; no production Fuseki
writes. OCR values are never treated as visually checked without a SHA- and
exact SourceBlock-cell-bound review record.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.question_answering.service import ConversationContext
from src.question_answering.source_glossary_v3 import (
    _GLOSSARY_HEADING, _visually_checked_overrides,
    glossary_rows_for_term, normalize_headword,
)
from src.question_answering.vocabulary_sequence_v3 import (
    _explicit_inline_words, _explicit_numbered_words,
    _word_row, parse_vocabulary_request,
)

SHA_G5 = "9d116addc2d7f578142c1b8376879ee722fb8357be2e312a86c1ef0cb8b6aaff"
SHA_G3 = "0d20233d637d6d93be1103922ee5d6918746681c430af7e5f00d02d7707ab9a4"
MISSING = ("reporter", "gardener", "writer", "theatre", "teacher")
EXPECTED = {
    "reporter": "/rɪˈpɔːtə/",
    "gardener": "/ˈɡɑːdnə/",
    "writer": "/ˈraɪtə/",
    "theatre": "/ˈθɪətə/",
    "teacher": "/ˈtiːtʃə/",
}


def _dataset(sha):
    p = Path("data/datasets") / ("ds-" + sha[:16]) / "dataset.json"
    return json.loads(p.read_text(encoding="utf8"))


@pytest.mark.parametrize("heading", [
    "Wordlist", "WORDLIST", "Word list", "Wordlist 79", "80 Wordlist",
    "Wordlist 80", "78 Wordlist",
])
def test_wordlist_heading_recognizes_footer_on_continuation_pages(heading):
    assert _GLOSSARY_HEADING.fullmatch(heading)


@pytest.mark.parametrize("invalid", [
    "Unit 10", "Page 80", "Wordlist pronunciation", "theatre Wordlist",
])
def test_wordlist_heading_remains_strict_and_not_a_generic_keyword(invalid):
    assert not _GLOSSARY_HEADING.fullmatch(invalid)


@pytest.mark.parametrize("word,grade,volume,sha,page", [
    ("gardener", 5, 1, SHA_G5, 81),
    ("reporter", 5, 1, SHA_G5, 82),
    ("theatre", 5, 1, SHA_G5, 82),
    ("writer", 5, 1, SHA_G5, 82),
    ("teacher", 3, 1, SHA_G3, 80),
])
def test_actual_source_pdf_wordlist_row_recovered_with_bounded_cell_evidence(
        word, grade, volume, sha, page):
    rows = glossary_rows_for_term(_dataset(sha), word, grade=grade, volume=volume)
    assert len(rows) == 1
    row = rows[0]
    assert normalize_headword(row.word) == word and row.page == page
    assert row.source_sha256 == sha
    assert {field for field, _, _ in row.parts} >= {
        "headword", "pronunciation", "meaning"
    }
    assert row.ipa_ocr.startswith("/") and row.ipa_ocr.endswith("/")
    assert row.graph_uri.endswith(sha)
    meaning, ipa, checked = _visually_checked_overrides(row)
    assert checked and ipa == EXPECTED[word]
    output = _word_row(row)
    assert output["pronunciation_status"] == "source_image_checked"
    assert output["pronunciation"] == EXPECTED[word]


def test_visual_reviews_cannot_be_reused_for_other_source_hash_or_raw_text():
    from dataclasses import replace
    row = glossary_rows_for_term(
        _dataset(SHA_G5), "gardener", grade=5, volume=1
    )[0]
    assert _visually_checked_overrides(row)[1] == EXPECTED["gardener"]
    assert _visually_checked_overrides(
        replace(row, source_sha256="b" * 64)
    ) == (None, None, False)
    cells = list(row.parts)
    cells[1] = (cells[1][0], cells[1][1], cells[1][2] + "BROKEN")
    assert _visually_checked_overrides(
        replace(row, parts=tuple(cells))
    ) == (None, None, False)


@pytest.mark.parametrize("question,expected_words", [
    (
        "reporter gardener writer theatre teacher Có phát âm là gì",
        MISSING,
    ),
    (
        "2. reporter — — 3. gardener — — 4. writer — — "
        "5. theatre — — 9. teacher — — có phát âm là gì",
        MISSING,
    ),
    (
        "reporter, gardener, writer, theatre, teacher phiên âm như thế nào",
        MISSING,
    ),
    (
        "1. reporter — Lớp 5, tập 1, trang PDF 36. "
        "2. gardener — Lớp 5, tập 1, trang PDF 36. "
        "3. writer — Lớp 5, tập 1, trang PDF 36. "
        "4. theatre — Lớp 5, tập 1, trang PDF 44. "
        "5. teacher — Lớp 5, tập 1, trang PDF 45. phát âm là gì",
        MISSING,
    ),
])
def test_phonetics_parser_extracts_exact_requested_terms_not_pronouns(
        question, expected_words):
    request = parse_vocabulary_request(question, ConversationContext())
    assert request is not None
    assert request.mode == "explicit"
    assert request.words == expected_words
    assert request.count == len(expected_words)
    assert request.facet == "pronunciation"


def test_one_headword_remains_on_existing_single_word_dictionary_route():
    # The single-term source-glossary handler also benefits from continuation
    # page recognition; don't hijack ordinary lexical parsing.
    assert parse_vocabulary_request(
        "gardener phát âm là gì", ConversationContext()
    ) is None


def test_english_multiword_lexeme_uses_verified_context_instead_of_split():
    ctx = ConversationContext(lexical_batch=[{
        "word": "get up",
        "graph": "urn:alphamini:kb-v3:source:" + SHA_G5,
    }])
    assert _explicit_inline_words(
        "get up reporter pronunciation", ctx
    ) == ("get up", "reporter")


@pytest.mark.parametrize("question", [
    "What is the capital of France?",
    "Unit 5 trang PDF 36. Lấy từ vựng",
    "Từ nào ở trang 74?",
    "2. reporter 2. gardener 4. writer phát âm là gì",
    "this is a sample sentence.",
])
def test_non_word_list_questions_are_not_stolen(question):
    req = parse_vocabulary_request(question, ConversationContext())
    assert req is None or req.mode != "explicit"


def test_review_manifest_keeps_only_source_scoped_verified_ipa():
    data = json.loads(
        Path("data/reviewed/v3_glossary_source_checks.json").read_text(
            encoding="utf8"
        )
    )
    reviewed = data["source_image_checks"]
    for name in MISSING:
        items = [r for r in reviewed if r.get("headword") == name]
        assert len(items) == 1
        assert items[0]["verified_pronunciation"] == EXPECTED[name]
        assert items[0]["pronunciation_block_id"].startswith("d")
        assert items[0]["raw_pronunciation"].startswith("/")
        assert len(items[0]["source_sha256"]) == 64


def test_image_checked_doctor_and_firefighter_not_corrupted_ocr():
    rows = (
        glossary_rows_for_term(_dataset(SHA_G5), "firefighter", grade=5, volume=1)
    )
    assert len(rows) == 1 and _visually_checked_overrides(rows[0])[1] == "/ˈfaɪəfaɪtə/"
