"""Tests cho chat endpoints (POST /api/chat + GET /api/chat/examples).

Dùng TestClient (in-process), KHÔNG spawn server thật, KHÔNG cần Fuseki
(bọc parse_and_query bằng monkeypatch để test logic NLP end-to-end).
"""
from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from src.ingestion import web
from src.ingestion.web import app
from src.kb.query_engine import QueryResult


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


# Mock FusekiClient to avoid real network/DB calls
class _FakeResult:
    def __init__(self, bindings: list[dict[str, dict[str, str]]]):
        self._bindings = bindings

    def get(self, key: str, default=None):
        if key == "results":
            return {"bindings": self._bindings}
        return default


class _FakeFC:
    def __init__(self, rows: list[dict[str, str]]):
        self.rows = rows

    def query(self, sparql: str) -> _FakeResult:
        return _FakeResult([{k: {"value": v} for k, v in row.items()} for row in self.rows])


@pytest.fixture
def fake_fc():
    return _FakeFC([
        {"vocab": "https://.../v1", "lemma": "apple", "pos": "noun", "ipa": "ˈæp.əl", "unit": "https://.../u1"},
        {"vocab": "https://.../v2", "lemma": "banana", "pos": "noun", "ipa": "bəˈnæn.ə", "unit": "https://.../u1"},
    ])


# --- /api/chat/examples ---

def test_chat_examples(client):
    r = client.get("/api/chat/examples")
    assert r.status_code == 200
    body = r.json()
    assert "examples" in body
    assert len(body["examples"]) >= 6
    assert all(isinstance(s, str) for s in body["examples"])


# --- /api/chat  empty ---

def test_chat_empty(client):
    r = client.post("/api/chat", json={"question": ""})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["pattern"] == "empty"
    assert body["count"] == 0
    assert body["reply"]
    assert isinstance(body["suggestions"], list)


def test_chat_whitespace_only(client):
    r = client.post("/api/chat", json={"question": "   "})
    assert r.status_code == 200
    assert r.json()["pattern"] == "empty"


def test_chat_no_question_field(client):
    r = client.post("/api/chat", json={})
    # Pydantic validation sẽ 422 (question is required)
    assert r.status_code == 422


# --- /api/chat  nomatch ---

def test_chat_nomatch(client):
    """Câu không khớp pattern nào → trả hint + suggestions."""
    r = client.post("/api/chat", json={"question": "abcdef ghijk xyz"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["pattern"] == "nomatch"
    assert "thử" in body["reply"].lower() or "mẫu" in body["reply"].lower()
    assert len(body["suggestions"]) >= 2


# --- /api/chat  success với mock Fuseki ---

def test_chat_with_vocab_grade_query(client, fake_fc, monkeypatch):
    monkeypatch.setattr(web, "_get_fc", lambda: fake_fc)

    r = client.post("/api/chat", json={"question": "từ vựng lớp 3"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["pattern"] == "vocab_grade"
    assert body["count"] == 2
    assert "apple" in body["reply"]
    assert "banana" in body["reply"]
    # suggestions có 3 câu follow-up
    assert isinstance(body["suggestions"], list)
    assert len(body["suggestions"]) >= 1
    # raw rows có columns + rows
    assert body["raw"]["columns"]
    assert len(body["raw"]["rows"]) == 2


def test_chat_with_list_grades_query(client, monkeypatch):
    monkeypatch.setattr(web, "_get_fc", lambda: _FakeFC([
        {"grade": "https://alphamini.edu.vn/GS-G1", "label": "Lớp 1"},
        {"grade": "https://alphamini.edu.vn/GS-G3", "label": "Lớp 3"},
    ]))

    r = client.post("/api/chat", json={"question": "danh sách lớp"})
    assert r.status_code == 200
    body = r.json()
    assert body["pattern"] == "list_grades"
    assert body["count"] == 2


def test_chat_with_topic_query(client, monkeypatch):
    monkeypatch.setattr(web, "_get_fc", lambda: _FakeFC([
        {"topic": "https://.../t1", "label": "Family"},
    ]))

    r = client.post("/api/chat", json={"question": "chủ đề family"})
    assert r.status_code == 200
    body = r.json()
    assert body["pattern"] == "topic"
    assert "family" in body["reply"].lower()


# --- /api/chat  history ---

def test_chat_with_history(client, fake_fc, monkeypatch):
    """History field là optional; nếu có vẫn pass."""
    monkeypatch.setattr(web, "_get_fc", lambda: fake_fc)

    history = [
        {"role": "user", "text": "xin chào"},
        {"role": "assistant", "text": "Em chào anh"},
    ]
    r = client.post("/api/chat", json={
        "question": "từ vựng lớp 3",
        "history": history,
    })
    assert r.status_code == 200
    assert r.json()["pattern"] == "vocab_grade"


# --- /api/chat  unique suggestions & no-repeat ---

def test_chat_does_not_repeat_user_question_in_suggestions(client, fake_fc, monkeypatch):
    monkeypatch.setattr(web, "_get_fc", lambda: fake_fc)

    r = client.post("/api/chat", json={"question": "từ vựng lớp 3"})
    assert r.status_code == 200
    sugg = r.json()["suggestions"]
    # Phải không trùng question gốc
    for s in sugg:
        assert s.lower() != "từ vựng lớp 3"
