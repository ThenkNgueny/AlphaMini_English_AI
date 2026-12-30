"""Unit comparison is a source-backed multi-Unit operation, not a single-Unit fallback."""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from src.question_answering.source_unit_comparison_v1 import parse_unit_comparison
from src.web.app import app


@pytest.mark.parametrize("question,units", [
    ("So sánh Unit 7 và Unit 8 lớp 4.", (7, 8)),
    ("Compare Unit 7 and Unit 8 grade 4", (7, 8)),
    ("So sánh Unit 7 và 8 lớp 4", (7, 8)),
    ("Unit 7 và Unit 8 lớp 4 khác nhau thế nào?", (7, 8)),
    ("Đối chiếu Unit 3 và Unit 4 lớp 6", (3, 4)),
])
def test_general_multi_unit_parser(question, units):
    assert parse_unit_comparison(question).units == units


@pytest.mark.parametrize("question", [
    "Unit 7 lớp 4 học gì?",
    "So sánh Unit 1 lớp 3 và lớp 4",
    "Từ bike nghĩa là gì?",
])
def test_not_steal_other_intents(question):
    assert parse_unit_comparison(question) is None


def test_workspace_chat_source_backed_comparison():
    with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50101)) as c:
        r = c.post("/api/chat", json={
            "question": "So sánh Unit 7 và Unit 8 lớp 4.",
            "session_id": uuid4().hex,
            "grade_scope": 4, "kb_enabled": True,
            "rag_enabled": True, "ollama_enabled": False,
        })
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["intent"] == "COMPARE_UNITS", data
        assert not data["error"], data
        assert "Unit 7" in data["answer_text"]
        assert "Unit 8" in data["answer_text"]
        assert data["evidence"], data
        assert all(str((e.get("raw") or {}).get("grade")) == "4"
                   for e in data["evidence"])


def test_robot_web_chat_source_backed_comparison(monkeypatch):
    from src.web import routes_robot
    monkeypatch.setattr(routes_robot.s, "start_runtime", lambda: None)
    with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50101)) as c:
        r = c.post("/api/robot/education/chat", json={
            "robot_id": "web",
            "question": "So sánh Unit 7 và Unit 8 lớp 4.",
            "speak": False,
        })
        assert r.status_code == 200, r.text
        data = r.json()
        assert "Unit 7" in data["display_text"], data
        assert "Unit 8" in data["display_text"], data
        assert "Chưa xác định được một Unit cụ thể" not in data["display_text"]
