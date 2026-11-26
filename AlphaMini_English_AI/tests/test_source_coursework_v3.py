"""Exercise/Review QA uses only book evidence; never fabricates exam answers."""
from __future__ import annotations

import pytest
from rdflib import RDF, URIRef

from src.kb.source_lesson_knowledge_v3 import (
    EX, _coursework_kind, verify_lesson_shacl,
)
from src.question_answering.question_understanding_v3 import analyze_question
from src.question_answering.source_coursework_v3 import (
    _read_query, _select, _same_review_in_next_page,
)


@pytest.mark.parametrize("question,intent,grade,volume,page,unit", [
    ("Cho tôi bài tập lớp 5 tập 2", "GET_EXERCISE", 5, 2, None, None),
    ("Bài tập Unit 8 lớp 5 tập 1", "GET_EXERCISE", 5, 1, None, 8),
    ("Bài tập trang 38 lớp 5 tập 2", "GET_EXERCISE", 5, 2, 38, None),
    ("Lấy Review 3 lớp 5 tập 2", "GET_REVIEW", 5, 2, None, None),
    ("Bài tập Review 3 lớp 5 tập 2", "GET_REVIEW", 5, 2, None, None),
    ("Cho tui bài kiểm tra lớp 5 tập 2", "GET_TEST", 5, 2, None, None),
    ("Show exercises from grade 5 volume 2 on page 38", "GET_EXERCISE", 5, 2, 38, None),
    ("Show tests from grade 4 volume 1", "GET_TEST", 4, 1, None, None),
    ("Giải bài tập trang 38 lớp 5 tập 2", "GET_EXERCISE", 5, 2, 38, None),
])
def test_vi_en_review_exercise_test_routing(question, intent, grade, volume, page, unit):
    u = analyze_question(question)
    assert u.route == ("source_page_exercises" if page is not None and intent in
                       ("GET_EXERCISE", "GET_ACTIVITY") else "source_coursework")
    assert u.issue is None
    assert u.intent.intent == intent
    assert u.entities.grades == [grade] and u.entities.volumes == [volume]
    assert (u.entities.pages == [page]) if page is not None else not u.entities.pages
    assert (u.entities.units == [unit]) if unit is not None else not u.entities.units


def test_unspecified_book_asks_for_scope_not_random_exercise():
    u = analyze_question("Cho tui bài tập")
    assert u.issue == "exercise_scope_missing"
    assert u.route == "clarification"


@pytest.mark.parametrize("text,kind,expected", [
    ("Review 3", "heading", "review"),
    ("Review1", "heading", "review"),
    ("Self-check", "heading", "review"),
    ("Fun time 2", "heading", "review"),
    ("Test 2", "heading", "test"),
    ("Listen and tick.", "heading", "instruction"),
    ("Read and complete.", "other", "instruction"),
    ("2.", "exercise", "exercise"),
    ("Review & Fun time", "example_sentence", None),
    ("Test 1", "other", None),  # a footer is not verified a heading
    ("Review 3", "heading", None), # book-map front matter
])
def test_only_source_printed_type_and_headings(text, kind, expected):
    page = 3 if text == "Review 3" and expected is None else 37
    result = _coursework_kind(
        {"normalized_text": text, "content_type": kind}, page)
    assert (result[1] if result else None) == expected


def test_section_filter_and_formal_test_fallback_do_not_mislabel_review():
    rows = [
        {"kind": "review", "text": "Review 3", "blockId": "b1"},
        {"kind": "review", "text": "Review 4", "blockId": "b2"},
        {"kind": "instruction", "text": "Read and tick", "blockId": "b3"},
    ]
    review, note = _select(rows, intent="GET_REVIEW",
                           question="Lấy Review 3 lớp 5 tập 2")
    assert [r["text"] for r in review] == ["Review 3"]
    assert note is None
    tests, fallback = _select(rows, intent="GET_TEST",
                              question="Cho bài kiểm tra lớp 5 tập 2")
    assert len(tests) == 2 and fallback
    assert all(r["kind"] == "review" for r in tests)


def test_review_cross_page_only_when_source_footer_repeats_exact_review_number():
    assert _same_review_in_next_page("Review 3", [
        {"label": "Review 3 37", "blockId": "b0040"}])
    assert not _same_review_in_next_page("Review 3", [
        {"label": "Review 4 39", "blockId": "b0040"}])
    assert not _same_review_in_next_page("Review 3", [
        {"label": "Review 13 37", "blockId": "b0040"}])
    assert not _same_review_in_next_page("Extension activities", [
        {"label": "Review 3 37"}])


def test_no_unverified_source_graph_is_accepted():
    with pytest.raises(ValueError, match="Invalid textbook source graph"):
        _read_query([("urn:evil:foreign-data", 1, 100)])
    with pytest.raises(ValueError, match="Invalid textbook source graph"):
        _read_query([("urn:alphamini:kb-v3:source:" + "a"*64, 9, 8)])
    graph = _read_query([("urn:alphamini:kb-v3:source:" + "a"*64, 37, 39)])
    assert "lesson-source-knowledge" in graph
    assert "ex:sourceActivityKind" in graph
    assert "ex:sourceBlockId ?blockId" in graph
    assert "ex:labelEn ?text" not in graph
    assert "GS-SOURCE-DATASET-" + "a"*64 in graph


def test_missing_exercise_source_fields_are_shacl_invalid():
    from rdflib import Graph
    graph = Graph()
    sample = URIRef("urn:sample:fake-exercise")
    graph.add((sample, RDF.type, EX.SourceExerciseEvidence))
    with pytest.raises(ValueError, match="SHACL FAILED"):
        verify_lesson_shacl(graph)
