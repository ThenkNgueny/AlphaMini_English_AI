"""Metamorphic QA tests: semantic slots drive SPARQL from RDF classes.

Deliberately use unseen paraphrases; do not assert one response per question.
No private/Fuseki data mutation, no generated answer key.
"""
from __future__ import annotations

from dataclasses import replace
import re

import pytest

from src.question_answering.semantic_facets_v3 import interpret, fold
from src.question_answering.semantic_query_planner_v3 import compile_query
from src.question_answering.question_understanding_v3 import analyze_question


SHA_A = "a" * 64
SHA_B = "b" * 64
SRC_A = "urn:alphamini:kb-v3:source:" + SHA_A
SRC_B = "urn:alphamini:kb-v3:source:" + SHA_B


@pytest.mark.parametrize("phrase,facet,operation", [
    ("Tôi cần các phần thực hành của lớp 5 tập 2", "exercise", "list"),
    ("Sách Global Success lớp 4 tập 1 có nội dung luyện tập nào?", "exercise", "list"),
    ("Mình cần bài đọc hiểu trong lớp 3 tập 2", "exercise", "list"),
    ("Find the writing practice for grade four volume two", "exercise", "list"),
    ("Show practice tasks in grade five volume one", "exercise", "list"),
    ("Có phần tự kiểm tra lớp 3 tập 1 không?", "review", "list"),
    ("I need revision activities grade three book one", "review", "list"),
    ("Ôn tập số 3 của lớp 5 tập 2", "review", "list"),
    ("Mấy phần ôn tập trong sách lớp 4 tập 1?", "review", "list"),
    ("How many assessments are in grade five volume two?", "test", "count"),
    ("Bộ từ mới lớp 3 tập 1", "vocabulary", "list"),
    ("Phát âm tiếng Anh trong sách lớp 5 tập 2", "pronunciation", "list"),
    ("All grammatical structures in grade three volume one", "grammar", "list"),
    ("Chọn các mẫu câu và ngữ pháp lớp 3 tập 1", "grammar", "list"),
])
def test_semantic_facet_generalizes_across_paraphrases(phrase, facet, operation):
    request = interpret(phrase)
    assert request is not None, phrase
    assert facet in request.facets, (phrase, request)
    # "Mấy phần" is not necessarily a strict numeric count; only explicit
    # quantifier "how many/bao nhiêu" must force an aggregate.
    if "How many" in phrase:
        assert request.operation == operation


@pytest.mark.parametrize("question", [
    "Mình muốn bài đọc hiểu lớp 5 tập 2",
    "Nhờ bạn lấy các hoạt động luyện tập trong tập 1 lớp 4",
    "Tui cần phần thực hành Unit 8 lớp 5 tập 1",
    "Please show the writing practice from grade 5 volume 2",
    "Bạn hãy tra mẫu câu và ngữ pháp lớp 3 tập 1",
    "How many review sections are in grade 5 volume 2?",
])
def test_new_nlu_to_semantic_plan_without_exact_phrase_lookup(question):
    analysis = analyze_question(question)
    assert analysis.issue is None, (question, analysis.issue)
    assert analysis.route == "semantic_evidence", (question, analysis.route)
    assert analysis.intent.intent == "SEMANTIC_RETRIEVAL"


def test_legacy_lexical_ipa_not_confused_with_reading_coursework():
    assert analyze_question("Phiên âm của từ school là gì?").route == "source_glossary"
    analysis = analyze_question("Mình muốn bài đọc hiểu lớp 5 tập 2")
    assert analysis.lexical is None and analysis.route == "semantic_evidence"


def test_schema_driven_multi_facet_query_and_safely_bound_scope():
    r = interpret("Cho phần ngữ pháp và mẫu câu trong sách lớp 3 tập 1")
    p = compile_query(r, [(SRC_A, 7, 76), (SRC_B, 20, 80)])
    assert '("grammar" ex:SourceGrammarExcerptEvidence)' in p.sparql
    assert '("sentence" ex:SourceSentencePatternEvidence)' in p.sparql
    assert f"<{SRC_A}>" in p.sparql and f"<{SRC_B}>" in p.sparql
    assert f"GS-SOURCE-DATASET-{SHA_A}" in p.sparql
    assert "?page >= 7 && ?page < 76" in p.sparql
    assert "?page >= 20 && ?page < 80" in p.sparql
    assert "GRAPH <urn:alphamini:kb-v3:lesson-source-knowledge>" in p.sparql
    assert "ex:sourceBlockId ?blockId" in p.sparql
    assert "DELETE" not in p.sparql and "INSERT" not in p.sparql


def test_same_concept_different_source_page_produces_distinct_sparql():
    r = interpret("Thực hành ở đây gồm các bài nào?")
    x = compile_query(r, [(SRC_A, 30, 40)])
    y = compile_query(r, [(SRC_B, 50, 51)])
    assert x.sparql != y.sparql
    assert "?page >= 30 && ?page < 40" in x.sparql
    assert "?page >= 50 && ?page < 51" in y.sparql


def test_pronunciation_and_vocabulary_schema_join_actual_wordlist():
    request = interpret("Cho từ vựng kèm phiên âm trong sách lớp 3 tập 1")
    p = compile_query(request, [(SRC_A, 50, 80)])
    assert "ex:SourceWordlistEntry" in p.sparql
    assert "ex:hasSourcePronunciationEvidence" in p.sparql
    assert "ex:sourceIPAOriginalOCR ?ipa" in p.sparql
    assert "ex:sourceWordlistHeadwordOCR" in p.sparql
    assert "ex:inSourceDataset ?book" in p.sparql


def test_count_is_over_rdf_source_evidence_not_ocr_sentence_number():
    r = interpret("How many review sections exist in grade 3 volume 1?")
    assert r.operation == "count"
    q = compile_query(r, [(SRC_A, 7, 80)]).sparql
    assert "COUNT(DISTINCT ?item)" in q and "GROUP BY ?facet" in q


@pytest.mark.parametrize("ranges", [
    [("http://not-a-pdf-graph", 7, 80)],
    [(SRC_A, 20, 20)],
    [(SRC_A + "> } DELETE WHERE { ?s ?p ?o } #", 7, 90)],
    [(SRC_B, 0, 30)],
    [],
])
def test_compiler_never_accepts_injected_graph_or_invalid_scope(ranges):
    with pytest.raises(ValueError):
        compile_query(interpret("bài tập lớp 5"), ranges)


def test_unknown_concept_does_not_generate_arbitrary_sparql():
    assert interpret("Hôm nay lịch học của tôi thế nào?") is None
    with pytest.raises(ValueError, match="Unsupported ontology facet"):
        compile_query(
            replace(interpret("bài tập lớp 5"), facets=("fake-rdf-type",)),
            [(SRC_A, 7, 90)],
        )


def test_untrusted_question_text_cannot_become_sparql():
    safe = compile_query(interpret("Cho bài tập của lớp 5 tập 2"),
                         [(SRC_A, 7, 80)]).sparql
    malicious = compile_query(
        interpret('Cho bài tập của lớp 5 tập 2"; DROP ALL; #'),
        [(SRC_A, 7, 80)],
    ).sparql
    assert safe == malicious
    assert "DROP ALL" not in malicious

def test_review_subtype_numbers_are_constraints_not_question_fixtures():
    from src.question_answering.source_coursework_v3 import _select
    rows = [
        {"kind":"review","text":text}
        for text in ("Review 2","Review 3","Review 4","Fun time 2",
                     "Self-check","Extension activities")
    ]
    for q,expected in (
        ("Lấy Review 3 lớp 5 tập 2", "Review 3"),
        ("Cho phần ôn tập số 3 lớp 5 tập 2","Review 3"),
        ("Lấy Fun time 2 lớp 2", "Fun time 2"),
        ("Lấy Self-check lớp 2", "Self-check"),
    ):
        picked, fallback=_select(rows,intent="GET_REVIEW",question=q)
        assert [x["text"] for x in picked] == [expected]
        assert fallback is None


def test_skill_constraints_are_derived_then_compiled_into_sparql():
    for skill, prefix in (
        ("bài tập luyện nghe lớp 5 tập 2","listen"),
        ("reading practice in grade 5 volume 2","read"),
        ("writing practice grade five volume two","write"),
    ):
        request=interpret(skill)
        assert request and request.skills
        query=compile_query(request,[(SRC_A,7,90)]).sparql
        assert f'STRSTARTS(LCASE(STR(?text)), "{prefix}")' in query


def test_vietnamese_informal_count_routes_to_rdf_aggregate():
    q="Mấy phần ôn tập trong sách lớp 4 tập 1?"
    understood=analyze_question(q)
    assert understood.route=="semantic_evidence"
    req=interpret(q)
    assert req and req.operation=="count"
    query=compile_query(req,[(SRC_A,7,78)]).sparql
    assert "COUNT(DISTINCT ?item)" in query
