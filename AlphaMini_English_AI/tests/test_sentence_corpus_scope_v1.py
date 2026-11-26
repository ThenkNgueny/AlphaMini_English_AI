"""Corpus sentence retrieval must obey grade/volume/Unit and requested count.

Regression: 'one sentence Grade 1 Unit 1' must not return ten sentences
from Grade 3 just because a global SourceBlock matched first.
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from src.question_answering.source_sentence_batch_v3 import (
    SentenceRequest, _scoped_source_books, parse_sentence_request,
)
from src.question_answering.graph_scope import BookIndex
from src.web.app import app
from src.web import db as webdb


@pytest.mark.parametrize("query,wanted,grade,volume,unit", [
    ("Cho một câu tiếng Anh trong Unit 1 lớp 1 tập 1.", 1, 1, 1, 1),
    ("Give one sourced English sentence from Unit 1 Grade 1 Volume 1.", 1, 1, 1, 1),
    ("Cho 2 câu tiếng Anh trong Unit 1 lớp 3 tập 2.", 2, 3, 2, 1),
    ("Give three English sentences in Grade 8 Volume 1.", 3, 8, 1, None),
    ("Lấy 5 câu tiếng Anh lớp 4 tập 1.", 5, 4, 1, None),
    ("Give 4 English sentences in Grade 6 Volume 2.", 4, 6, 2, None),
])
def test_corpus_parser_keeps_explicit_scope_and_requested_count(
        query, wanted, grade, volume, unit):
    parsed = parse_sentence_request(query, context=None)
    assert parsed is not None
    assert parsed.mode == "corpus"
    assert (parsed.count, parsed.grade, parsed.volume, parsed.unit) == (
        wanted, grade, volume, unit
    )


def test_corpus_source_books_restrict_to_requested_book_and_unit_pages():
    sha = "16c56ba97ee9c2a2602a50f793865a0ea3a5eda8d0fb991b840efc6cb0ba0a4c"
    g1 = "urn:alphamini:kb-v3:source:" + sha
    g2 = "urn:alphamini:kb-v3:source:" + "a" * 64
    fake_index = SimpleNamespace(
        dataset_graphs=[g1, g2],
        dataset_books={
            g1: [BookIndex(uri="book1", grade=1, volume=1)],
            g2: [BookIndex(uri="book2", grade=3, volume=1)],
        },
    )
    service = SimpleNamespace(_graph_index=lambda: fake_index)
    graphs, _, page_ranges = _scoped_source_books(
        service, SentenceRequest("corpus", 1, grade=1, volume=1, unit=1)
    )
    assert graphs == [g1]
    assert page_ranges == [(g1, 6, 9)]
    # A wrong grade cannot escape to another source graph.
    graphs, _, page_ranges = _scoped_source_books(
        service, SentenceRequest("corpus", 1, grade=12, volume=1, unit=1)
    )
    assert graphs == [] and page_ranges == []


@pytest.mark.parametrize("question", [
    "Cho một câu tiếng Anh có nguồn trong Unit 1 lớp 1 tập 1.",
    "Give one sourced English sentence from Unit 1 Grade 1 Volume 1.",
])
def test_real_api_return_is_single_and_same_book_unit(question, tmp_path, monkeypatch):
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "scoped-sentences.sqlite")
    with TestClient(app) as client:
        result = client.post("/api/chat", json={
            "question": question, "kb_enabled": True,
            "rag_enabled": False, "ollama_enabled": False,
        })
    assert result.status_code == 200
    payload = result.json()
    assert payload["intent"] == "GET_ENGLISH_SENTENCES"
    assert len(payload["rows"]) == 1
    row = payload["rows"][0]
    assert int(row["grade"]) == 1 and int(row["volume"]) == 1
    assert row["graph"] == "urn:alphamini:kb-v3:source:16c56ba97ee9c2a2602a50f793865a0ea3a5eda8d0fb991b840efc6cb0ba0a4c"
    assert int(row["page"]) in (6, 7, 8)
    assert "1/1" in payload["answer_text"]
    assert "Lớp 3" not in payload["answer_text"]
    assert payload["coverage"]["status"] == "REGISTERED_SCOPE_COMPLETE"
    assert "SELECT" in (payload["sparql_query"] or "")


def test_corpus_missing_volume_never_uses_other_grades(tmp_path, monkeypatch):
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "missing-book.sqlite")
    with TestClient(app) as client:
        response = client.post("/api/chat", json={
            "question": "Give one English sentence from Grade 7 Volume 2.",
            "kb_enabled": True, "rag_enabled": False,
        })
    assert response.status_code == 200
    d = response.json()
    assert d["rows"] == []
    assert d["coverage"]["status"] == "OUTSIDE_CONFIGURED_VOLUMES"
    assert "không có tập 2" in d["answer_text"].lower()
