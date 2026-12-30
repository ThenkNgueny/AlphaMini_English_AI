"""Small isolated regressions for the Robot Chat question boundary."""
from unittest.mock import patch

import pytest

from src.robot import education_client as ed
from src.web import db


def core_result(sid, answer, *, route=None, intent="CLARIFICATION_NEEDED", evidence=None):
    return {"session_id": sid, "answer_text": answer, "intent": intent,
            "evidence": evidence or [], "rows": [], "route": route, "error": None}


def robot_session():
    session = ed.Session(require_lesson_scope=True)
    session.scope.update(grade_scope=1, unit_scope=1, ollama_enabled=False)
    return session


@pytest.mark.parametrize("typed,normalized", [
    ("Lấy từ vựng Unit một lớp một", "Lấy từ vựng Unit 1 lớp 1"),
    ("lay tu vung unit muoi mot lop bon tap hai", "lay tu vung unit 11 lop 4 tap 2"),
    ("Lấy từ vựng Unit 1 lớp 1", "Lấy từ vựng Unit 1 lớp 1"),
    ("Từ map có nghĩa gì?", "Từ map có nghĩa gì?"),
])
def test_typed_numbers_decode_explicit_slots_only(typed, normalized):
    session = ed.Session()
    with patch.object(ed, "request", return_value=core_result(session.sid, "Cần thêm dữ liệu.")) as core:
        session.ask(typed)
    assert core.call_args.args[1]["question"] == normalized
    assert core.call_args.args[1]["original_question"] == typed


def test_spelled_other_unit_is_blocked_without_calling_core(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", tmp_path / "robot.sqlite")
    db.init_db()
    session = robot_session()
    with patch.object(ed, "request", side_effect=AssertionError("out-of-scope request reached Core")):
        result = session.ask("Lấy từ vựng Unit hai lớp một")
    assert result["intent"] == "ROBOT_SCOPE_BLOCKED"
    assert not result["evidence"] and not result["spoken_text"]


@pytest.mark.parametrize("route", [
    "replay_without_verified_answer", "verified_followup_scope_clarification",
    "unit_typo_clarification", "deictic_without_verified_word",
])
def test_known_clarification_is_visible_and_only_safe_notices_are_spoken(route):
    session = robot_session()
    msg = "Em muốn hỏi từ nào?"
    with patch.object(ed, "request", return_value=core_result(session.sid, msg, route=route)):
        result = session.ask("Từ đó nghĩa là gì?")
    assert result["answer_text"] == msg
    assert result["intent"] == "CLARIFICATION_NEEDED"
    assert not result["evidence"]
    if route in {"verified_followup_scope_clarification","deictic_without_verified_word"}:
        assert result["spoken_text"]==msg
    else:
        assert not result["spoken_text"]


@pytest.mark.parametrize("route,intent,rows", [
    ("fake", "GET_WORD_ENTRY", []),
    ("fake", "CLARIFICATION_NEEDED", []),
    ("deictic_without_verified_word", "GET_WORD_ENTRY", []),
    ("deictic_without_verified_word", "CLARIFICATION_NEEDED", [{"word": "book"}]),
])
def test_an_unverified_nonclarification_cannot_bypass_unit_scope(tmp_path, monkeypatch, route, intent, rows):
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", tmp_path / "robot.sqlite")
    db.init_db()
    session = robot_session()
    def fake_core(_path, question):
        db.append_chat_message(session.sid, role="user", content=question["question"])
        db.append_chat_message(session.sid, role="assistant", content="Không có nguồn")
        return dict(core_result(session.sid, "Không có nguồn", route=route, intent=intent), rows=rows)
    with patch.object(ed, "request", side_effect=fake_core):
        result = session.ask("Từ book nghĩa là gì?")
    assert result["intent"] == "ROBOT_SCOPE_BLOCKED"
    assert not result["evidence"] and not result["spoken_text"]
