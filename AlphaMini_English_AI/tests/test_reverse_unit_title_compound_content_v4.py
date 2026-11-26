"""Regression for user question combining reverse Unit title + learning content.

The grade and Unit must resolve by exact source-verified printed heading;
"what does it teach" must be answered from same physical source, not treated
as part of the heading or ignored by a one-intent router.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from src.question_answering.service import ConversationContext
from src.question_answering.source_unit_reverse_title_v3 import (
    _safe_title_candidate, _title_matches, parse_reverse_unit_title_request,
)
from src.web import db as webdb
from src.web.app import app
from src.web.qa_backend_v3 import create_web_qa


@pytest.mark.parametrize("question", [
    "At the street market học về cái gì , và là unit mấy của lớp mấy",
    "At the street market học về điều gì và là Unit mấy của lớp mấy?",
    "At the street market dạy học về cái gì và là Unit mấy của lớp mấy",
    "At the street market học gì và là Unit mấy?",
    "At the street market là Unit mấy và học về cái gì?",
    "At the street market có nội dung gì và là unit mấy lớp mấy?",
    "At the street market nói về cái gì và là Unit mấy của lớp mấy?",
    "At the street market học về cái gì, và thuộc lớp nào, Unit mấy?",
])
def test_unquoted_compound_reverse_title_parser(question):
    parsed=parse_reverse_unit_title_request(question)
    assert parsed is not None, question
    assert parsed.include_overview is True, parsed
    assert parsed.unquoted_title=="at the street market", parsed


def test_only_identical_verified_title_is_matched_not_a_partial_title():
    question="At the street market học về cái gì , và là Unit mấy lớp mấy"
    parsed=parse_reverse_unit_title_request(question)
    rows=[
        {"unit_title":"At the street market", "grade":"1"},
        {"unit_title":"At the street", "grade":"2"},
        {"unit_title":"At the street market adventure", "grade":"3"},
        {"unit_title":"At the market", "grade":"4"},
    ]
    assert [r["grade"] for r in _title_matches(question,parsed,rows)]==["1"]
    assert _safe_title_candidate(
        "At the street market học về cái gì và"
    )=="at the street market"


@pytest.mark.parametrize("question",[
    "Unit 3 học về cái gì?",
    "Từ vựng trong Unit 3 lớp 1 là gì?",
    "Tên Unit 3 của 12 lớp Global Success?",
    "Lớp 1 có bao nhiêu Unit?",
])
def test_compound_intent_correction_does_not_hijack_neighbor_queries(question):
    assert parse_reverse_unit_title_request(question) is None


def test_real_source_qa_returns_both_unit_identity_and_grounded_teaching_content():
    question="At the street market học về cái gì , và là unit mấy của lớp mấy"
    service=create_web_qa(ConversationContext()).service
    service.analysis_mode="kb_only"
    result=service.ask(question)
    assert result.error is None, result.answer_text
    assert result.intent.intent=="FIND_UNIT_BY_TITLE"
    assert len(result.graphs)==1
    assert "At the street market" in result.answer_text
    assert "Unit 3" in result.answer_text
    assert "lớp 1" in result.answer_text
    assert "tập 1" in result.answer_text
    assert "trang PDF 14" in result.answer_text
    assert "**Chủ đề:**" in result.answer_text
    assert "**Từ vựng trong Unit:**" in result.answer_text
    assert "**Mẫu câu trong Unit:**" in result.answer_text
    assert "apple" in result.answer_text
    assert {int(row["grade"]) for row in result.rows}=={1}
    assert {int(row["unit_number"]) for row in result.rows if row.get("unit_number")}=={3}
    assert all(row.get("graph") in result.graphs for row in result.rows)
    assert result.rows


def test_real_chat_route_compound_identity_and_content(tmp_path, monkeypatch):
    monkeypatch.setattr(webdb,"DEFAULT_DB_PATH",tmp_path/"qa-compound-reverse.sqlite")
    with TestClient(app) as client:
        response=client.post("/api/chat",json={
            "question":"At the street market học về cái gì , và là unit mấy của lớp mấy",
            "kb_enabled":True,"rag_enabled":False,"ollama_enabled":False,
        })
    assert response.status_code==200,response.text[:800]
    result=response.json()
    assert result["error"] is None
    assert result["intent"]=="FIND_UNIT_BY_TITLE"
    assert len(result["graphs"])==1
    assert "Unit 3" in result["answer_text"]
    assert "lớp 1" in result["answer_text"]
    assert "**Chủ đề:**" in result["answer_text"]
    assert "**Từ vựng trong Unit:**" in result["answer_text"]
    assert len(result["rows"])>=3
