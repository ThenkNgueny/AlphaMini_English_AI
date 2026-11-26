"""Source-backed end-to-end inverse-title regression across the ENTIRE corpus.

Enumerate the actual Fuseki Unit catalogue rather than hardcoding any Unit
answer into fixtures. Exact-title reverse lookup must work for each book/Unit,
including OCR-joined headings, when TaiLieu is absent. TestClient exercises
the same /api/chat native KB+RAG toggle used by the local Workbench.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.question_answering.entity_linker import EntityLinkingResult
from src.question_answering.intent_classifier import IntentDecision
from src.question_answering.service import ConversationContext
from src.question_answering.source_unit_catalogue_v3 import answer_source_unit_catalogue
from src.question_answering.source_unit_reverse_title_v3 import (
    parse_reverse_unit_title_request, _title_matches,
)
from src.web.qa_backend_v3 import create_web_qa
from src.web import db as webdb
from src.web.app import app


@pytest.fixture(scope="module")
def authentic_unit_catalogue():
    service = create_web_qa(ConversationContext()).service
    entities = EntityLinkingResult()
    entities.all_requested = True
    answer = answer_source_unit_catalogue(
        service, "Liệt kê tất cả các Unit có nguồn PDF",
        entities=entities,
        intent=IntentDecision("LIST_UNITS", .99, "full_book_source_evidence"),
    )
    assert answer.error is None
    assert len(answer.rows) == 170
    assert {int(r["grade"]) for r in answer.rows} == set(range(1, 13))
    assert len({r["graph"] for r in answer.rows}) == 16
    assert all(r.get("block") and r.get("page") and r.get("unit_title")
               for r in answer.rows)
    return answer.rows


def test_all_verified_170_titles_can_be_looked_up_dynamically(
        authentic_unit_catalogue):
    """Every title in each of 16 books must work; no fixed answer list."""
    errors = []
    for source in authentic_unit_catalogue:
        title = source["unit_title"]
        question = f'"{title}" là Unit mấy và thuộc lớp nào?'
        request = parse_reverse_unit_title_request(question)
        if request is None:
            errors.append((source["grade"], source["unit_number"],
                           title, "not parsed"))
            continue
        matches = _title_matches(question, request, authentic_unit_catalogue)
        if source not in matches:
            errors.append((source["grade"], source["unit_number"],
                           title, "source not found"))
    assert errors == [], errors[:25]


def test_unquoted_english_heading_references_are_data_driven(
        authentic_unit_catalogue):
    failures = []
    for source in authentic_unit_catalogue:
        title = source["unit_title"]
        # Both Vietnamese leading-title and English trailing-title frames
        # are frequent; include all source title lengths including OCR joins.
        question = f"Bài {title} thuộc lớp nào?"
        request = parse_reverse_unit_title_request(question)
        matches = (_title_matches(question, request, authentic_unit_catalogue)
                   if request else [])
        if source not in matches:
            failures.append((title, source["grade"], source["unit_number"]))
    assert not failures, failures[:20]


def test_true_web_chat_two_turns_reverse_title_and_no_source_leakage(
        tmp_path, monkeypatch):
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "chat-db.sqlite")
    monkeypatch.setenv("ALPHAMINI_SOURCE_PDF_ROOT",
                       str(tmp_path / "deleted-TaiLieu"))
    with TestClient(app) as client:
        list_q = "Đưa cho tui tất cả các Unit của lớp 1"
        first = client.post("/api/chat", json={
            "question": list_q, "kb_enabled": True,
            "rag_enabled": True, "ollama_enabled": False,
        })
        assert first.status_code == 200
        listing = first.json()
        assert listing["error"] is None
        assert listing["intent"] == "LIST_UNITS"
        assert len(listing["rows"]) == 16
        assert all(row.get("graph") and row.get("block") and row.get("page")
                   for row in listing["rows"])
        # Extract the user-mentioned reference FROM the actual previous
        # Fuseki listing, not a fixture mapping.
        example = next(r for r in listing["rows"]
                       if r["unit_title"].casefold() == "at the lake")
        for question in (
            f'{example["unit_title"]} là unit nào và nằm ở sách lớp mấy',
            f'"{example["unit_title"]}" là unit mấy của sách lớp nào',
        ):
            response = client.post("/api/chat", json={
                "question": question, "session_id": listing["session_id"],
                "kb_enabled": True, "rag_enabled": True,
                "ollama_enabled": False,
            })
            assert response.status_code == 200
            data = response.json()
            assert data["intent"] == "FIND_UNIT_BY_TITLE"
            assert data["error"] is None
            assert len(data["rows"]) == 1
            row = data["rows"][0]
            assert (row["grade"], row["unit_number"], row["volume"]) == (
                example["grade"], example["unit_number"], example["volume"])
            assert row["page"] == example["page"]
            assert row["graph"] == example["graph"]
            assert row["block"] == example["block"]
            assert str(example["unit_title"]) in data["answer_text"]
            assert len(data["evidence"]) >= 1
            assert data["source_mode"] == "kb_rag"


def test_other_grades_and_unavailable_title_via_chat(
        tmp_path, monkeypatch, authentic_unit_catalogue):
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "other.db")
    monkeypatch.setenv("ALPHAMINI_SOURCE_PDF_ROOT",
                       str(tmp_path / "missing-source"))
    representatives = []
    for grade in (3, 6, 8, 12):
        representatives.append(
            next(r for r in authentic_unit_catalogue
                 if int(r["grade"]) == grade and r.get("unit_title"))
        )
    with TestClient(app) as client:
        for source in representatives:
            question = f'"{source["unit_title"]}" là Unit mấy của lớp nào?'
            reply = client.post("/api/chat", json={
                "question": question,
                "kb_enabled": True, "rag_enabled": False,
                "ollama_enabled": False,
            })
            assert reply.status_code == 200
            data = reply.json()
            assert data["error"] is None, (question, data["answer_text"])
            assert data["intent"] == "FIND_UNIT_BY_TITLE"
            assert any(
                row["graph"] == source["graph"]
                and row["unit_number"] == source["unit_number"]
                and row["grade"] == source["grade"]
                for row in data["rows"]
            ), question
        missing = client.post("/api/chat", json={
            "question": '"Definitely Not a Real Global Success Unit" là Unit nào?',
            "kb_enabled": True, "rag_enabled": False,
            "ollama_enabled": False,
        })
        data = missing.json()
        assert missing.status_code == 200
        assert data["intent"] == "FIND_UNIT_BY_TITLE"
        assert data["error"] == "reverse_unit_title_not_found"
        assert not data["rows"]
        assert "Chưa tìm thấy Unit" in data["answer_text"]


def test_chat_ui_preserves_multiline_book_list_instead_of_one_long_line():
    css = Path("src/web/static/css/workbench-v4.css").read_text("utf8")
    assert ".workbench-content .ai-chat-thread .msg-body{" in css
    rule = css.split(".workbench-content .ai-chat-thread .msg-body{", 1)[1].split("}",1)[0]
    assert "white-space:pre-wrap" in rule
