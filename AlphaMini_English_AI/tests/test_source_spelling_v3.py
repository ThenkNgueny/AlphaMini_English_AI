"""Grounded typo suggestions + copied book/page links (KB-only).

No actual Fuseki writes or model requests; source readback is mocked only where
explicitly labelled, and live API acceptance is conducted separately.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.question_answering import source_spelling_v3 as spelling
from src.question_answering.entity_linker import EntityLinkingResult, link_entities
from src.question_answering.service import ConversationContext
from src.question_answering.source_glossary_v3 import (
    GlossaryRow, glossary_rows_for_term, normalize_headword,
)
from src.question_answering.vocabulary_sequence_v3 import parse_vocabulary_request

SHA = "9d116addc2d7f578142c1b8376879ee722fb8357be2e312a86c1ef0cb8b6aaff"
GRAPH = "urn:alphamini:kb-v3:source:" + SHA
FILENAME = "data/datasets/ds-" + SHA[:16] + "/dataset.json"


@pytest.mark.parametrize("text", [
    "eporter  Lớp 5 · Tập 1 · Trang PDF 82",
    "eporter Lớp 5 Tập 1 Trang PDF 82",
    "eporter lớp 5, tập 1, trang 82",
    "từ eporter lớp 5 tập 1 trang PDF 82",
    "eporter lớp 5 tập 1 trang PDF 82 có phát âm là gì",
])
def test_scoped_word_locator_is_lexical_not_generic_book_summary(text):
    assert spelling.parse_scoped_word(text) == spelling.ScopedWord("eporter", 5, 1, 82)
    extracted = link_entities(text)
    assert extracted.grades == [5] and extracted.volumes == [1]
    assert extracted.pages == [82] and extracted.scope == "page"


@pytest.mark.parametrize("text", [
    "Lớp 5 · Tập 1 · Trang PDF 82",
    "Lấy 10 từ vựng lớp 5 tập 1 trang PDF 82",
    "Unit 5 lớp 5 tập 1 trang PDF 82",
    "eporter lớp 5 tập 1",  # no page, don't guess where
    "eporter lớp 5 tập 1 trang 82 SELECT ?s WHERE {}",
    "eporter lớp 7 tập 1 trang PDF 82",
])
def test_scoped_word_parser_never_steals_ordinary_book_or_untrusted_query(text):
    assert spelling.parse_scoped_word(text) is None


@pytest.mark.parametrize("before,after", [
    ("eporter", "reporter"),
    ("gardner", "gardener"),
    ("reporetr", "reporter"),
    ("reportar", "reporter"),
    ("schoool", "school"),
])
def test_generic_one_edit_orthography_proposal(before, after):
    assert spelling._single_typo(before, after)
    assert spelling._single_typo(after, before)


@pytest.mark.parametrize("before,after", [
    ("reporter", "reporter"),  # exact word isn't a suggestion
    ("eporter", "theatre"),
    ("cat", "car"),  # too short; one edit is unreliable
    ("teacher", "reporter"),
    ("report", "reporter"),  # two missing characters
    ("two words", "twowords"),
])
def test_no_false_or_unsafe_spelling_rewrite(before, after):
    assert not spelling._single_typo(before, after)


def _real_wordlist_rows():
    data = json.loads(Path(FILENAME).read_text(encoding="utf8"))
    assert data["source_sha256"] == SHA
    rows = glossary_rows_for_term(data, "reporter", grade=5, volume=1)
    assert len(rows) == 1 and rows[0].page == 82
    return rows


def _fake_service():
    index = SimpleNamespace(
        dataset_graphs=[GRAPH],
        dataset_books={GRAPH: [SimpleNamespace(grade=5, volume=1)]},
    )
    return SimpleNamespace(
        _graph_index=lambda: index, context=ConversationContext(),
    )


def test_real_pdf_wordlist_has_exact_source_cells_for_proposed_reporter():
    row = _real_wordlist_rows()[0]
    assert normalize_headword(row.word) == "reporter"
    assert {part[0] for part in row.parts} >= {
        "headword", "pronunciation", "meaning"
    }
    assert row.graph_uri == GRAPH
    assert "reporter" in row.parts[0][2].lower()


def test_verified_source_proposal_is_displayed_but_not_silently_promoted(monkeypatch):
    rows = _real_wordlist_rows()
    service = _fake_service()
    monkeypatch.setattr(
        spelling, "_scoped_rows",
        lambda unused, entities: (rows, [GRAPH]),
    )
    checks = []
    def validate(_, requested):
        checks.extend(requested)
        return list(requested), "SELECT source readback", {}
    monkeypatch.setattr(spelling, "_validated_rows", validate)
    result = spelling.answer_scoped_word(
        service, "eporter Lớp 5 · Tập 1 · Trang PDF 82",
        spelling.ScopedWord("eporter", 5, 1, 82),
    )
    assert result.error is None
    assert result.intent.intent == "SUGGEST_WORD_SPELLING"
    assert len(checks) == 1 and checks[0].word.startswith("reporter")
    assert result.rows[0]["kind"] == "spelling_suggestion"
    assert result.rows[0]["requested_word"] == "eporter"
    assert result.rows[0]["word"] == "reporter"
    assert "không tìm thấy đúng" in result.answer_text.lower()
    assert "có phải" in result.answer_text.lower()
    assert "trang PDF 82" in result.answer_text
    assert "rɪˈpɔːtə" in result.answer_text
    assert result.sparql_query and "sourceBlockId" in result.sparql_query
    assert service.context.lexical_term is None


def test_no_fuseki_readback_means_no_proposed_word(monkeypatch):
    rows = _real_wordlist_rows()
    monkeypatch.setattr(
        spelling, "_scoped_rows", lambda unused, entities: (rows, [GRAPH])
    )
    monkeypatch.setattr(
        spelling, "_validated_rows", lambda unused, requested: ([], "", {})
    )
    result = spelling.answer_scoped_word(
        _fake_service(), "eporter lớp 5 tập 1 trang PDF 82",
        spelling.ScopedWord("eporter", 5, 1, 82),
    )
    assert result.intent.intent == "FIND_SCOPED_WORD"
    assert result.error == "scoped_word_not_found"
    assert not result.rows and not result.graphs


def test_verified_exact_word_same_book_and_page_works(monkeypatch):
    rows = _real_wordlist_rows()
    monkeypatch.setattr(spelling, "_scoped_rows", lambda svc, ent: (rows, [GRAPH]))
    monkeypatch.setattr(
        spelling, "_validated_rows", lambda unused, selected: (list(selected), "", {})
    )
    result = spelling.answer_scoped_word(
        _fake_service(), "reporter Lớp 5 Tập 1 Trang PDF 82",
        spelling.ScopedWord("reporter", 5, 1, 82),
    )
    assert result.error is None and result.intent.intent == "FIND_SCOPED_WORD"
    assert result.rows[0]["word"] == "reporter"
    assert "trang PDF 82" in result.answer_text
    assert "không tìm thấy" not in result.answer_text.lower()


def test_wrong_page_cannot_borrow_spelling_candidate_from_another_page(monkeypatch):
    rows = _real_wordlist_rows()
    monkeypatch.setattr(spelling, "_scoped_rows", lambda svc, ent: (rows, [GRAPH]))
    result = spelling.answer_scoped_word(
        _fake_service(), "eporter Lớp 5 Tập 1 Trang PDF 83",
        spelling.ScopedWord("eporter", 5, 1, 83),
    )
    assert result.error == "scoped_word_not_found"
    assert not result.rows


def test_missing_batch_headword_can_be_suggested_without_becoming_verified(monkeypatch):
    rows = _real_wordlist_rows()
    monkeypatch.setattr(
        spelling, "_validated_rows", lambda unused, requested: (list(requested), "", {})
    )
    suggestions = spelling.checked_spelling_suggestions(
        _fake_service(), "eporter", rows,
    )
    assert len(suggestions) == 1
    assert suggestions[0]["word"] == "reporter"
    assert suggestions[0]["graph"] == GRAPH
    assert spelling.checked_spelling_suggestions(
        _fake_service(), "reporter", rows,
    ) == []


def test_elliptical_pronunciation_uses_only_existing_verified_context():
    query = "Có phát âm là gì"
    assert parse_vocabulary_request(query, ConversationContext()) is None
    ctx = ConversationContext(
        lexical_batch=[{
            "word": "reporter",
            "graph": GRAPH,
            "block": "d9d116addc2d7f578142c1b83-p0082-b0001",
            "grade": "5", "volume": "1", "page": "82",
            "kind": "vocabulary",
        }],
    )
    parsed = parse_vocabulary_request(query, ctx)
    assert parsed is not None
    assert parsed.mode == "previous" and parsed.count == 1
    assert parsed.facet == "pronunciation"


def test_original_inline_typo_is_kept_explicit_pending_source_verification():
    q = "eporter  gardener writer theatre teacher Có phát âm là gì"
    req = parse_vocabulary_request(q, ConversationContext())
    assert req is not None
    assert req.mode == "explicit"
    assert req.words == ("eporter", "gardener", "writer", "theatre", "teacher")
