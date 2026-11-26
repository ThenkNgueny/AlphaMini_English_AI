"""Regression for colloquial Vietnamese full-Unit catalogues in Chat.

Source-backed Unit lists must retain both volumes, titles, page evidence,
and never be confused with an exact-word Unit occurrence or one numbered Unit.
No production grades, Unit numbers or fixed answers are embedded here.
"""
from types import SimpleNamespace

import pytest

from src.question_answering.entity_linker import link_entities
from src.question_answering.hybrid_router_v3 import assess_question
from src.question_answering.intent_classifier import classify_intent
from src.question_answering.question_understanding_v3 import analyze_question
from src.question_answering.service import ConversationContext
from src.question_answering.source_unit_catalogue_v3 import (
    answer_source_unit_catalogue,
)

SOURCE = "urn:alphamini:kb-v3:source:"
G_A = SOURCE + "a" * 64
G_B = SOURCE + "b" * 64
G_C = SOURCE + "c" * 64


@pytest.mark.parametrize("q", [
    "Lấy cho tui tất cả unit của sách lớp 3",
    "Liệt kê tất cả Unit trong sách Tiếng Anh lớp 3",
    "Cho tôi danh sách toàn bộ bài học lớp 3",
    "Lấy toàn bộ các Unit trong sách lớp 3",
    "List all units in grade 3",
    "Các Unit trong sách lớp 3 tập 2 là gì?",
    "Cho mình 4 unit trong sách lớp 3",
])
def test_plural_unit_catalogue_paraphrases_are_list_units(q):
    understanding = analyze_question(q)
    assert classify_intent(q).intent == "LIST_UNITS"
    assert understanding.intent.intent == "LIST_UNITS"
    assert understanding.issue is None
    assert understanding.entities.grades == [3]
    assert not assess_question(q, ConversationContext()).need_model


@pytest.mark.parametrize("q,intent", [
    ("Unit 5 có những nội dung gì?", "GET_UNIT_INFO"),
    ("Lấy cho tôi Unit 5 lớp 3", "GET_UNIT_INFO"),
    ("Có bao nhiêu Unit trong sách lớp 3?", "COUNT"),
    ("Lấy 3 câu tiếng Anh có từ school", "GET_WORD_USAGE"),
])
def test_specific_unit_and_other_tasks_not_swallowed(q, intent):
    assert classify_intent(q).intent == intent


def _service():
    index = SimpleNamespace(
        dataset_graphs=[G_A,G_B,G_C],
        dataset_books={
            G_A:[SimpleNamespace(grade=3,volume=1)],
            G_B:[SimpleNamespace(grade=3,volume=2)],
            G_C:[SimpleNamespace(grade=4,volume=1)],
        },
    )
    ctx = ConversationContext()
    ctx.lexical_grade = 5
    ctx.lexical_volume = 2
    return SimpleNamespace(
        context=ctx, _graph_index=lambda:index,
    )


def _mock_source_sections(_service, graphs, _rdf):
    original = {
        G_A:{
            "sections":[(9,"unit",1,"Hello"),(15,"unit",2,"Our names"),
                        (21,"break",None,None)],
            "heading_blocks":{1:"daaaaaaaa-p0009-b0001",
                              2:"daaaaaaaa-p0015-b0001"}},
        G_B:{
            "sections":[(6,"unit",11,"Family time"),
                        (12,"unit",12,"Jobs")],
            "heading_blocks":{11:"dbbbbbbbb-p0006-b0001",
                              12:"dbbbbbbbb-p0012-b0001"}},
        G_C:{
            "sections":[(8,"unit",1,"My friends")],
            "heading_blocks":{1:"dcccccccc-p0008-b0001"}},
    }
    return {g:{**original[g],"sparql":"SELECT ?g ?blockId ?pageNum WHERE { ?b ?p ?o }"}
            for g in graphs}


def test_complete_catalogue_returns_source_proof_across_two_volumes(monkeypatch):
    monkeypatch.setattr(
        "src.question_answering.source_unit_catalogue_v3._source_ranges",
        lambda _svc, graphs:{g:[] for g in graphs},
    )
    monkeypatch.setattr(
        "src.question_answering.source_unit_catalogue_v3._unit_sections",
        _mock_source_sections,
    )
    svc=_service()
    q="Lấy cho tui tất cả unit của sách lớp 3"
    rows=answer_source_unit_catalogue(
        svc,q,entities=link_entities(q),
        intent=classify_intent(q),
    )
    assert rows.error is None
    assert rows.intent.intent == "LIST_UNITS"
    assert len(rows.rows) == 4
    assert [r["unit"] for r in rows.rows] == [
        "Unit 1 – Hello", "Unit 2 – Our names",
        "Unit 11 – Family time", "Unit 12 – Jobs",
    ]
    assert [(r["volume"],r["page"]) for r in rows.rows] == [
        ("1","9"),("1","15"),("2","6"),("2","12"),
    ]
    assert all(r["graph"] in (G_A,G_B) for r in rows.rows)
    assert all(r["block"] and r["unit_title"] and r["source_type"]
               for r in rows.rows)
    assert "Tập 1 (2 Unit)" in rows.answer_text
    assert "Tập 2 (2 Unit)" in rows.answer_text
    assert "Unit 12 – Jobs" in rows.answer_text
    assert G_C not in rows.graphs
    assert rows.sparql_query is not None
    # Context from earlier lexical question did not override grade or volume.
    assert svc.context.lexical_grade == 5
    assert svc.context.lexical_volume == 2


def test_explicit_volume_and_count_do_not_overrun(monkeypatch):
    monkeypatch.setattr(
        "src.question_answering.source_unit_catalogue_v3._source_ranges",
        lambda svc, graphs:{g:[] for g in graphs},
    )
    monkeypatch.setattr(
        "src.question_answering.source_unit_catalogue_v3._unit_sections",
        _mock_source_sections,
    )
    q="Cho mình 1 unit của sách lớp 3 tập 2"
    result=answer_source_unit_catalogue(
        _service(),q,entities=link_entities(q),
        intent=classify_intent(q),
    )
    assert len(result.rows) == 1
    assert result.rows[0]["unit_number"] == "11"
    assert result.rows[0]["volume"] == "2"
    assert "Đang hiển thị 1/2" in result.answer_text


def test_missing_grade_rejected_without_inventing_books():
    svc=SimpleNamespace(
        context=ConversationContext(),
        _graph_index=lambda:SimpleNamespace(dataset_graphs=[],dataset_books={}),
    )
    q="Lấy cho tui tất cả unit của sách lớp 3"
    r=answer_source_unit_catalogue(
        svc,q,entities=link_entities(q),intent=classify_intent(q),
    )
    assert r.error == "source_scope_not_found"
    assert r.rows == []
