"""Natural language all-grades selection must update both chat scopes.

The switch is explicit, persists user+assistant messages, clears Unit lock,
and never turns an ordinary grade-specific knowledge question into a switch.
"""
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from src.question_answering.learning_selection_v1 import parse_selection
from src.robot import education_client
from src.web import db, routes_robot
from src.web.app import app


@pytest.mark.parametrize("question", [
    "Tôi muốn học full 12 lớp",
    "Chuyển sang tất cả các lớp",
    "Học từ lớp 1 đến lớp 12",
    "Cho em học toàn bộ 12 lớp nhé",
    "Mình muốn học tất cả các lớp",
    "Đổi sang full 12 lớp",
])
def test_explicit_all_grades_selection(question):
    parsed = parse_selection(question)
    assert parsed is not None and parsed.all_grades
    assert parsed.grade is None and parsed.unit is None


@pytest.mark.parametrize("question", [
    "Học lớp 12", "Unit 2 lớp 4 học gì?",
    "Cho biết từ vựng lớp 12", "Lớp 1 đến lớp 12 khác nhau thế nào?",
    "Môn tiếng Anh lớp 12 học gì?",
])
def test_grade_question_is_not_scope_command(question):
    parsed = parse_selection(question)
    assert parsed is None or not parsed.all_grades


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", tmp_path / "chat.sqlite")
    monkeypatch.setattr(routes_robot.s, "start_runtime", lambda: None)
    monkeypatch.setattr(routes_robot.s, "_education_busy", lambda _id: False)
    monkeypatch.setattr(routes_robot, "require_auth", lambda *a, **k: None)
    session = education_client.Session(require_lesson_scope=True)
    monkeypatch.setattr(routes_robot.s, "_education_session", lambda _id: session)
    with TestClient(app, base_url="http://127.0.0.1:8000",
                    client=("127.0.0.1", 50100)) as c:
        yield c, session


def test_robot_chat_grade4_to_all_to_grade3_and_back(client):
    c, session = client
    session.configure(dict(grade_scope=4, unit_scope=11,
                           kb_enabled=True, rag_enabled=True, ollama_enabled=False))
    sid = session.sid
    reply = c.post("/api/robot/education/chat", json={
        "robot_id": "web", "question": "Tôi muốn học full 12 lớp", "speak": False})
    assert reply.status_code == 200, reply.text
    data = reply.json()
    assert data["route"] == "learning_scope_selected"
    assert data["intent"] == "LEARNING_SCOPE_SELECTED"
    assert data["coverage"]["all_grades"] is True
    assert "1–12" in data["answer_text"]
    assert not data["evidence"] and not data["rows"]
    assert session.scope["all_grades"] is True
    assert session.scope["grade_scope"] is None
    assert session.scope["unit_scope"] is None
    assert session.sid == sid
    # Once unlocked by natural language, the same session must retrieve two
    # different registered grades without an out-of-scope rejection.
    for q in ("lấy unit 1 lớp 4", "lấy unit 1 lớp 12"):
        learned = c.post("/api/robot/education/chat", json={
            "robot_id": "web", "question": q, "speak": False,
        })
        assert learned.status_code == 200, learned.text
        fact = learned.json()
        assert fact["error"] is None, fact["answer_text"]
        assert fact["evidence"], q
    assert session.scope["all_grades"] is True
    assert session.sid == sid

    history = c.get("/api/robot/education/history", params={"robot_id": "web"})
    assert history.status_code == 200, history.text
    assert any(x.get("content") == "Tôi muốn học full 12 lớp"
               for x in history.json()["messages"])

    reply = c.post("/api/robot/education/chat", json={
        "robot_id": "web", "question": "Chuyển sang lớp 3", "speak": False})
    assert reply.status_code == 200, reply.text
    assert reply.json()["route"] == "learning_scope_selected"
    assert session.scope["all_grades"] is False
    assert session.scope["grade_scope"] == 3

    reply = c.post("/api/robot/education/chat", json={
        "robot_id": "web", "question": "Chuyển sang tất cả các lớp", "speak": False})
    assert reply.status_code == 200, reply.text
    assert reply.json()["coverage"]["all_grades"] is True
    assert session.scope["all_grades"] is True


def test_other_grade_question_keeps_grade4_lock(client):
    c, session = client
    session.configure(dict(grade_scope=4, unit_scope=11,
                           kb_enabled=True, rag_enabled=True, ollama_enabled=False))
    reply = c.post("/api/robot/education/chat", json={
        "robot_id": "web", "question": "Unit 2 lớp 5 học gì?", "speak": False})
    assert reply.status_code == 200, reply.text
    assert session.scope["grade_scope"] == 4
    assert session.scope["unit_scope"] == 11
    assert not session.scope["all_grades"]
    assert reply.json()["route"] != "learning_scope_selected"


def test_nlp_chat_grade4_to_all_clears_filters(client):
    c, _ = client
    sid = "qa-all-" + uuid4().hex
    reply = c.post("/api/chat", json={
        "session_id": sid, "question": "Tôi muốn học full 12 lớp",
        "grade_scope": 4, "unit_scope": 11,
        "kb_enabled": True, "rag_enabled": True, "ollama_enabled": False})
    assert reply.status_code == 200, reply.text
    data = reply.json()
    assert data["route"] == "learning_scope_selected"
    assert data["grade_scope"] is None and data["unit_scope"] is None
    assert data["coverage"]["all_grades"] is True
    assert data["session_id"] == sid
    assert not data["evidence"]
    history = c.get("/api/chat/history", params={"session_id": sid})
    assert history.status_code == 200
    assert any(m.get("content") == "Tôi muốn học full 12 lớp"
               for m in history.json()["messages"])
