"""Multi-goal Unit lookup + source disambiguation across Chat turns.

Validates real API, real Fuseki headings, scope isolation, optional source
selection, and original 'teach what' facet without any title-specific route.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.question_answering.source_unit_reverse_title_v3 import (
    ReverseUnitTitleRequest,
    parse_reverse_unit_title_request,
    _title_matches,
    resume_pending_unit_title,
)
from src.question_answering.service import ConversationContext
from src.web import db as webdb
from src.web.app import app
from src.web.chat_context_v3 import (
    _validated_pending_unit_title, context_to_metadata, restore_chat_context,
)


@pytest.mark.parametrize("question,need_content", [
    ('"OURTETHOLIDAY" là unit mấy của sách lớp mấy , Dạy học về điều gì', True),
    ('"My new school" là Unit mấy của lớp nào, nội dung chính là gì?', True),
    ('"The kitchen" là Unit mấy và chủ đề dạy học?', True),
    ('"At the lake" là Unit mấy lớp nào và dạy về gì?', True),
    ('"At the lake" dạy học về điều gì?', True),
    ('"At the lake" what is this unit about?', True),
    ('"At the lake" thuộc lớp nào và có ngữ pháp gì?', True),
    ('"At the lake" là unit mấy lớp nào, từ vựng và ví dụ gồm gì?', True),
    ('"At the lake" là Unit mấy của lớp nào?', False),
    ('"At the lake" thuộc lớp nào?', False),
])
def test_typed_multi_facet_unit_query(question, need_content):
    req = parse_reverse_unit_title_request(question)
    assert req is not None
    assert req.include_overview is need_content


@pytest.mark.parametrize("question", [
    'Từ "lake" xuất hiện ở các Unit nào?',
    "List vocabulary from Unit 1 Grade 8",
    "How many Units are in Grade 5?",
    "Tên Unit 7 của 12 lớp",
    "Unit 11 lớp 6 tập 2 học về gì?",
])
def test_prior_lexical_and_numbered_routes_untouched(question):
    assert parse_reverse_unit_title_request(question) is None


def _call(client, question, *, session=None, rag=False):
    payload = {
        "question": question, "kb_enabled": True,
        "rag_enabled": rag, "ollama_enabled": False,
    }
    if session:
        payload["session_id"] = session
    res = client.post("/api/chat", json=payload)
    assert res.status_code == 200, res.text
    return res.json()


@pytest.fixture()
def api_client(tmp_path, monkeypatch):
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "unit-choice.sqlite")
    monkeypatch.setenv("ALPHAMINI_SOURCE_PDF_ROOT",
                       str(tmp_path / "no-original-source-pdfs"))
    with TestClient(app) as client:
        yield client


def test_real_chat_ambiguous_title_prompts_and_resumes_both_original_goals(api_client):
    question = '"OURTETHOLIDAY" là unit mấy của sách lớp mấy , Dạy học về điều gì'
    first = _call(api_client, question, rag=True)
    assert first["intent"] == "CLARIFICATION_NEEDED"
    assert first["error"] is None
    assert len(first["rows"]) == 2
    assert {(int(x["grade"]), int(x["unit_number"])) for x in first["rows"]} == {
        (5, 12), (6, 6),
    }
    assert first["source_mode"] == "kb_rag"
    assert "Bạn muốn chọn nguồn nào?" in first["answer_text"]
    assert "Cả 2" in first["answer_text"]
    assert "nội dung bài dạy" in first["answer_text"]
    assert all(r["graph"] and r["block"] and r["page"] for r in first["rows"])
    # The source selection must survive a real HTTP request and SQLite
    # context reconstruction, not a Python instance kept in memory.
    second = _call(api_client, "cả hai", session=first["session_id"], rag=True)
    assert second["intent"] == "FIND_UNIT_BY_TITLE"
    assert second["error"] is None
    assert len(second["graphs"]) == 2
    assert len(second["rows"]) >= 10
    assert "Lớp 5" in second["answer_text"] or "lớp 5" in second["answer_text"]
    assert "Lớp 6" in second["answer_text"] or "lớp 6" in second["answer_text"]
    assert "Unit 12" in second["answer_text"] and "Unit 6" in second["answer_text"]
    assert "Trọng tâm bài học" in second["answer_text"] or "Chủ đề" in second["answer_text"]
    assert "Từ vựng trong Unit" in second["answer_text"]
    assert all(x["graph"] in second["graphs"] for x in second["rows"]
               if "graph" in x)


@pytest.mark.parametrize("choice,expected_grade,expected_unit", [
    ("1", "5", "12"),
    ("2", "6", "6"),
    ("lớp 5", "5", "12"),
    ("lớp 6", "6", "6"),
])
def test_real_chat_selects_exact_one_source_without_losing_learning_goal(
        api_client, choice, expected_grade, expected_unit):
    question = '"OURTETHOLIDAY" là unit mấy lớp nào, dạy học về điều gì?'
    first = _call(api_client, question)
    assert first["intent"] == "CLARIFICATION_NEEDED"
    second = _call(api_client, choice, session=first["session_id"])
    assert second["intent"] == "FIND_UNIT_BY_TITLE"
    assert second["error"] is None
    assert len(second["graphs"]) == 1
    selected = first["rows"][0 if expected_grade == "5" else 1]
    assert second["graphs"] == [selected["graph"]]
    assert any(row.get("unit_number") == expected_unit and row.get("grade") == expected_grade
               for row in second["rows"])
    assert "Từ vựng trong Unit" in second["answer_text"]
    assert "Kỹ năng thực hành" in second["answer_text"]


def test_title_only_teach_request_is_clarified_not_misclassified(api_client):
    first = _call(api_client, '"OURTETHOLIDAY" dạy học về điều gì?')
    assert first["intent"] == "CLARIFICATION_NEEDED"
    assert len(first["rows"]) == 2
    second = _call(api_client, "3", session=first["session_id"])
    assert second["error"] is None and len(second["graphs"]) == 2
    assert "Từ vựng trong Unit" in second["answer_text"]


def test_new_full_question_cancels_old_choice_and_does_not_leak(api_client):
    first = _call(api_client, '"OURTETHOLIDAY" là unit nào và dạy gì?')
    assert first["intent"] == "CLARIFICATION_NEEDED"
    switched = _call(api_client, '"At the lake" là unit mấy lớp nào?',
                     session=first["session_id"])
    assert switched["intent"] == "FIND_UNIT_BY_TITLE"
    assert switched["error"] is None and len(switched["graphs"]) == 1
    # An old choice must not revive the unrelated Tet question.
    final = _call(api_client, "1", session=first["session_id"])
    assert "OURTETHOLIDAY" not in final["answer_text"]
    assert final["intent"] != "FIND_UNIT_BY_TITLE"


def test_new_grade_count_question_is_not_considered_a_bad_selection(api_client):
    first = _call(api_client, '"OURTETHOLIDAY" là unit nào và dạy gì?')
    assert first['intent'] == 'CLARIFICATION_NEEDED'
    second = _call(api_client, 'Lớp 1 có bao nhiêu Unit?',
                   session=first['session_id'])
    assert second['intent'] != 'FIND_UNIT_BY_TITLE'
    assert second['intent'] != 'CLARIFICATION_NEEDED'
    assert 'OURTETHOLIDAY' not in second['answer_text']


def test_other_chat_session_cannot_inherit_the_title_selection(api_client):
    first = _call(api_client, '"OURTETHOLIDAY" là unit nào và dạy gì?')
    assert first["intent"] == "CLARIFICATION_NEEDED"
    unscoped = _call(api_client, "2")
    assert unscoped["intent"] != "FIND_UNIT_BY_TITLE"
    assert "OURTETHOLIDAY" not in unscoped["answer_text"]


def test_invalid_choice_keeps_pending_then_valid_choice_resumes(api_client):
    first = _call(api_client, '"OURTETHOLIDAY" là unit nào và dạy gì?')
    rejected = _call(api_client, "lớp 12", session=first["session_id"])
    assert rejected["intent"] == "CLARIFICATION_NEEDED"
    assert rejected["error"] is None
    assert "lựa chọn" in rejected["answer_text"].lower()
    final = _call(api_client, "2", session=first["session_id"])
    assert final["error"] is None
    assert "lớp 6" in final["answer_text"].lower()


def test_pending_state_validation_rejects_unsafe_or_fake_source():
    options = [
        {"graph": f"urn:alphamini:kb-v3:source:{i:064x}",
         "block": f"d{i:032x}-p0020-b0001", "unit_title": "My school",
         "grade": i, "volume": 1, "unit_number": 3, "page": 20}
        for i in (2, 5)
    ]
    pending = {"v": 1, "title": "My school", "choices": options,
               "include_overview": True}
    assert _validated_pending_unit_title(pending) == pending
    assert _validated_pending_unit_title({
        **pending, "choices": [{**options[0], "graph": "http://evil.example/"}] + [options[1]]
    }) is None
    assert _validated_pending_unit_title({
        **pending, "choices": [{**options[0], "grade": 99}] + [options[1]]
    }) is None
    assert _validated_pending_unit_title({
        **pending, "choices": options[:1]
    }) is None


def test_pending_survives_metadata_roundtrip():
    ctx = ConversationContext(unit_title_pending={
        "v": 1, "title": "Planet Explorers", "include_overview": True,
        "choices": [
            {"graph": f"urn:alphamini:kb-v3:source:{i:064x}",
             "block": f"d{i:032x}-p0020-b0001", "unit_title": "Planet Explorers",
             "grade": i, "volume": 1, "unit_number": 3, "page": 20}
            for i in (3, 8)
        ],
    })
    meta = context_to_metadata(ctx)
    messages = [{"role": "assistant", "content": "question",
                 "meta": {"qa_context_v3": meta["unit_title_pending"]
                          if False else meta, "intent": "CLARIFICATION_NEEDED",
                          "error": None}}]
    restored = restore_chat_context(messages)
    assert restored.unit_title_pending == ctx.unit_title_pending


def test_ui_has_real_selection_controls_and_keyboard_followup():
    js = Path("src/web/static/js/chat.js").read_text("utf8")
    css = Path("src/web/static/css/workbench-v4.css").read_text("utf8")
    assert "data-unit-choice" in js
    assert 'button.dataset.unitChoice' in js
    assert "submitQuestion();" in js
    assert ".ai-unit-choices" in css
