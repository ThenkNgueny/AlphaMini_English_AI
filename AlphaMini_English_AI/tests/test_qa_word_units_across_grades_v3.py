"""Regression: ask WHICH Units contain any source word across the book collection.

Unit-aware requests must not degrade to raw word occurrence results, silently
inherit a prior grade or truncate to the old default of ten units.
"""
from __future__ import annotations

import pytest

from src.question_answering.lexical_intent_v3 import parse_lexical_question
from src.question_answering.source_unit_keyword_v3 import (
    UnitKeywordRequest, answer_unit_keyword_request, parse_unit_keyword_request,
)
from tests.test_source_unit_keyword_v3 import G3, G4, _service


@pytest.mark.parametrize("question", [
    'Từ "red" xuất hiện ở các unit nào trong 12 lớp',
    'Từ red xuất hiện ở những Unit nào trong 12 lớp?',
    'Liệt kê các Unit chứa từ red trong 12 lớp',
    'Which Units contain the word red across 12 grades?',
    'Từ red xuất hiện ở những Unit nào từ lớp 1 đến lớp 12?',
])
def test_all_grades_unit_lookup_routes_before_generic_lexical_occurrences(question):
    intent = parse_unit_keyword_request(question)
    assert intent is not None
    assert intent.word == "red"
    assert intent.grade is None
    assert intent.all_units is True
    lexical = parse_lexical_question(question)
    if lexical and lexical.intent == "FIND_WORD_OCCURRENCES":
        assert intent.all_units, "Unit-level intent must take precedence over page/block occurrences"


def test_range_request_uses_every_grade_not_only_range_endpoints():
    request = parse_unit_keyword_request(
        'Từ green xuất hiện ở những Unit nào từ lớp 2 đến lớp 9?'
    )
    assert request and request.grades == tuple(range(2, 10))
    assert request.all_units


@pytest.mark.parametrize("question", [
    'Từ red xuất hiện ở những trang nào trong 12 lớp?',
    'Unit 5 có từ red không?',
    'Từ red nghĩa là gì?',
])
def test_non_unit_listing_remains_on_existing_qa_path(question):
    assert parse_unit_keyword_request(question) is None


def test_single_grade_12_is_not_twelve_grades():
    request = parse_unit_keyword_request(
        'Từ "green" xuất hiện ở các Unit nào trong lớp 12?'
    )
    assert request and request.grade == 12 and request.all_units
    assert request.grades == ()


def test_numbered_request_remains_limited_to_requested_quantity():
    assert parse_unit_keyword_request('Hãy tìm 10 unit có từ "red"') == (
        UnitKeywordRequest("red", 10)
    )


def test_all_matching_units_deduplicated_and_explained_by_grade(monkeypatch):
    monkeypatch.setattr(
        "src.question_answering.source_unit_keyword_v3._source_ranges",
        lambda _service, graphs: {
            graph: [{"first": 7, "number": 1}, {"first": 14, "number": 2}]
            for graph in graphs
        },
    )
    service = _service()
    # The mock has 4 distinct Units matching the word "to", not 10 samples.
    question = 'Từ "to" xuất hiện ở các Unit nào trong 12 lớp?'
    parsed = parse_unit_keyword_request(question)
    result = answer_unit_keyword_request(service, question, parsed)
    assert result.error is None
    assert result.intent.intent == "FIND_UNITS_BY_WORD"
    assert len(result.rows) == 4
    assert "Tìm thấy 4 Unit" in result.answer_text
    assert "4/10" not in result.answer_text
    assert "**Lớp 3:**" in result.answer_text
    assert "**Lớp 4:**" in result.answer_text
    assert "Wordlist/mục lục" in result.answer_text
    assert {(row["grade"], row["volume"], row["unit_number"]) for row in result.rows} == {
        ("3", "1", "1"), ("3", "1", "2"),
        ("4", "1", "1"), ("4", "1", "2"),
    }
    assert all(row["source_type"] == "verified_source_block" for row in result.rows)
    assert all(row["block"] and row["graph"] in {G3, G4} for row in result.rows)


def test_semantic_qa_dispatches_unit_lookup_before_cross_grade(monkeypatch):
    # Regression for the actual Chat screenshot: the generic cross-grade
    # comparison previously intercepted a verified Unit lookup.
    from src.question_answering.semantic_qa_v3 import SourceBackedV3QA
    from src.question_answering import (
        source_unit_keyword_v3 as unit_module,
        cross_grade_query_v1 as cross_grade_module,
    )

    sentinel = object()
    monkeypatch.setattr(
        unit_module, "answer_unit_keyword_request",
        lambda service, question, request: sentinel,
    )
    monkeypatch.setattr(
        cross_grade_module, "parse_cross_grade_request",
        lambda question: pytest.fail("Cross-grade comparison must not intercept Unit lookup"),
    )
    service = object.__new__(SourceBackedV3QA)
    result = service.ask('Từ "red" xuất hiện ở các unit nào trong 12 lớp')
    assert result is sentinel


def test_short_typed_source_word_counts_but_unverified_ocr_does_not(monkeypatch):
    monkeypatch.setattr(
        "src.question_answering.source_unit_keyword_v3._source_ranges",
        lambda _service, graphs: {
            graph: [{"first": 7, "number": 1}, {"first": 14, "number": 2}]
            for graph in graphs
        },
    )
    service = _service()
    original_query = service.fuseki.query

    def query_with_typed_short_blocks(sparql):
        if "SELECT ?g ?blockId ?pageNum ?label ?sourceKind" not in sparql:
            return original_query(sparql)
        return {"results": {"bindings": [
            {
                "g": G3, "pageNum": "8", "label": "red",
                "sourceKind": "vocabulary",
                "blockId": "d" + "a" * 20 + "-p0008-b0025",
            },
            {
                "g": G4, "pageNum": "15", "label": "red.",
                "sourceKind": "dialogue",
                "blockId": "d" + "b" * 20 + "-p0015-b0027",
            },
            {
                "g": G3, "pageNum": "15", "label": "red",
                "sourceKind": "needs_review",
                "blockId": "d" + "a" * 20 + "-p0015-b0028",
            },
        ]}}

    service.fuseki.query = query_with_typed_short_blocks
    question = 'Từ "red" xuất hiện ở các unit nào trong 12 lớp'
    result = answer_unit_keyword_request(
        service, question, parse_unit_keyword_request(question)
    )
    assert result.error is None
    assert result.intent.intent == "FIND_UNITS_BY_WORD"
    assert {(row["grade"], row["unit_number"]) for row in result.rows} == {
        ("3", "1"), ("4", "2")
    }
    assert {row["source_kind"] for row in result.rows} == {
        "vocabulary", "dialogue"
    }
    assert "Tìm thấy 2 Unit" in result.answer_text
    assert "Wordlist/mục lục" in result.answer_text
