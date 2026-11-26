"""Regress the original multi-constraint Unit title + content QA failure.

A Unit ordinal alone is ambiguous across books. A verified Unit number AND
full Unit title in the same question must narrow to its source book before
the Unit-understanding engine builds an evidence-grounded teaching summary.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from src.question_answering.service import ConversationContext
from src.question_answering.source_unit_title_v3 import (
    _numbered_title_tail, _numbered_title_matches_tail,
    parse_unit_title_request,
)
from src.web import db as webdb
from src.web.app import app
from src.web.qa_backend_v3 import create_web_qa


@pytest.mark.parametrize("raw,title", [
    ("Unit 1 – All about me! dạy học về cái gì", "All about me!"),
    ("Unit 1 - All about me! học về cái gì?", "All about me!"),
    ("Unit 1: All about me! nói về gì", "All about me!"),
    ('Unit 1: "All about me!" dạy về cái gì', "All about me!"),
    ("Unit 1 — all about me! học nội dung gì", "All about me!"),
    ("Unit 1 All about me dạy học về cái gì", "All about me!"),
    ("Unit 1 có tên All about me! dạy về gì", "All about me!"),
    ("Unit 1 – My new school nói về cái gì", "MYNEWSCHOOL"),
    ("Unit 1 – Family life what is it about", "Family life"),
])
def test_full_source_title_matches_numbered_query_prefix(raw, title):
    tail=_numbered_title_tail(raw)
    assert tail is not None
    assert _numbered_title_matches_tail(tail[0],title)


@pytest.mark.parametrize("raw,title", [
    ("Unit 1 dạy học về cái gì", "All about me!"),
    ("Unit 1 – My friends nói về cái gì", "All about me!"),
    ("Unit 1 – All about me not quite nói về gì", "All about meeeee"),
    ("Unit 1 – How are you?", "Hello"),
    ("Unit 1 lớp 5 học gì", "My friends"),
])
def test_title_matching_never_uses_number_alone_or_partial_strings(raw,title):
    tail=_numbered_title_tail(raw)
    assert tail is not None
    assert not _numbered_title_matches_tail(tail[0],title)


def _service():
    svc=create_web_qa(ConversationContext()).service
    svc.analysis_mode="kb_only"
    return svc


@pytest.mark.parametrize("question,grade,fragment", [
    ("Unit 1 – All about me! dạy học về cái gì",5,"All about me!"),
    ("Unit 1: all about me! học về cái gì?",5,"All about me!"),
    ("Unit 1 - In the school playground nói về cái gì",1,"In the school playground"),
    ("Unit 1 – My friends dạy học về cái gì",4,"My friends"),
    ("Unit 1 – Family life dạy học về cái gì",10,"Family life"),
])
def test_real_16_book_source_catalogue_resolves_two_constraints(question,grade,fragment):
    svc=_service()
    request=parse_unit_title_request(question)
    assert request is not None
    result=svc.ask(question)
    assert result.error is None, result.answer_text[:450]
    assert result.intent.intent=="GET_UNIT_INFO"
    assert f"Unit 1 – {fragment}" in result.answer_text
    assert f"(Lớp {grade}," in result.answer_text
    assert len(result.graphs)==1
    assert result.rows
    assert {int(r["grade"]) for r in result.rows}=={grade}
    assert {int(r["unit_number"]) for r in result.rows}=={1}
    # Grade-specific curricula legitimately render different evidenced facets:
    # an upper-grade Unit may enumerate LANGUAGE/READING sections instead of
    # a short "Chủ đề" label. Do not manufacture a topic absent from the PDF.
    assert any(section in result.answer_text for section in (
        "Chủ đề", "Các phần học theo sách", "Trọng tâm bài học"
    ))
    assert any(section in result.answer_text for section in (
        "Trọng tâm bài học", "Nội dung giao tiếp", "Từ vựng trong Unit",
        "Mẫu câu trong Unit", "Các phần học theo sách"
    ))
    assert "Nguồn" in result.answer_text
    assert all(r["graph"]==result.graphs[0] and r["block"] and r["page"]
               for r in result.rows)


def test_ordinal_only_is_still_ambiguous_not_guessed():
    result=_service().ask("Unit 1 dạy học về cái gì")
    assert result.error=="ambiguous_unit_title"
    assert "Unit 1 – All about me!" in result.answer_text
    assert "Unit 1 – My friends" in result.answer_text


def test_number_title_conflict_not_silently_answered_from_some_other_unit():
    result=_service().ask("Unit 1 – Nonexistent printed chapter name dạy về gì?")
    assert result.error=="unit_number_title_mismatch"
    assert "Unit 1 – All about me!" not in result.answer_text


def test_actual_web_chat_api_full_title_and_learning_intent(tmp_path,monkeypatch):
    monkeypatch.setattr(webdb,"DEFAULT_DB_PATH",tmp_path/"qa-unit-constraint.sqlite")
    with TestClient(app) as client:
        response=client.post("/api/chat",json={
            "question":"Unit 1 – All about me! dạy học về cái gì",
            "kb_enabled":True,
            "rag_enabled":False,
            "ollama_enabled":False,
        })
    assert response.status_code==200,response.text[:600]
    data=response.json()
    assert data["error"] is None,data.get("answer_text","")[:500]
    assert data["intent"]=="GET_UNIT_INFO"
    assert "Unit 1 – All about me!" in data["answer_text"]
    assert "Lớp 5, tập 1" in data["answer_text"]
    assert "Chủ đề" in data["answer_text"]
    assert "Trọng tâm bài học" in data["answer_text"]
    assert "trang PDF 12" in data["answer_text"]
    assert {int(r["grade"]) for r in data["rows"]}=={5}
    assert {int(r["unit_number"]) for r in data["rows"]}=={1}
    assert len(data["graphs"])==1


@pytest.mark.parametrize("q,grade", [
    ("Unit 1 lớp 5 – All about me! dạy học về cái gì",5),
    ("Unit 1 của sách lớp 5 – All about me! dạy về gì",5),
])
def test_grade_locator_between_unit_number_and_title(q,grade):
    result=_service().ask(q)
    assert result.error is None, result.answer_text[:250]
    assert f"Lớp {grade}, tập 1" in result.answer_text
    assert {int(r["grade"]) for r in result.rows}=={grade}


def test_explicit_grade_and_unit_title_must_agree():
    result=_service().ask("Unit 1 lớp 6 – All about me! dạy học về cái gì")
    assert result.error=="unit_number_title_mismatch"
    assert "Unit 1 – MYNEWSCHOOL" not in result.answer_text


def test_single_named_unit_subject_not_hijacked_by_multi_grade_name_parser():
    from src.question_answering.source_multigrade_unit_titles_v3 import (
        parse_multigrade_unit_titles,
    )
    assert parse_multigrade_unit_titles(
        "Unit 1 – Nonexistent printed chapter name dạy về gì?"
    ) is None
