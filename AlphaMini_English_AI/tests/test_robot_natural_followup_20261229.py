"""Regression: natural robot conversation routes and evidence-bound Unit follow-ups."""
from __future__ import annotations

from threading import Event

import pytest

from src.robot import education_client, service
from src.web import db
from src.web.chat_tutor_conversation_v1 import intent
from src.question_answering.source_unit_study_summary_v2 import parse_study_intent


def test_greeting_and_learning_ambition_are_conversational_not_unknown():
    assert intent("Chào AlphaMini, hôm nay em muốn học tiếng Anh.") == "coach"
    assert intent("Chào Mini, so sánh Unit 7 và Unit 8 lớp 4") is None


def test_follow_up_patterns_prioritize_the_named_unit():
    for unit in (3, 7, 8, 12):
        query = f"Vậy Unit {unit} có mẫu câu nào? Hãy cho 3 ví dụ tiếng Anh."
        requested = parse_study_intent(query)
        assert requested is not None
        assert requested.unit_number == unit
        assert "grammar" in requested.facets


def test_lexical_sentence_and_unit_overview_remain_distinct():
    assert parse_study_intent("Đặt 3 câu với bike") is None
    assert parse_study_intent("Cho 3 câu từ Unit 8 lớp 4") is None


@pytest.mark.parametrize("start_without_wake", [False, True])
def test_twenty_spoken_turns_stay_in_one_chat(tmp_path, monkeypatch, start_without_wake):
    questions = [
        "Mình muốn luyện nói tiếng Anh.",
        "I like reading stories.", "I read every evening.",
        "I prefer funny stories.", "I read with my sister.",
        "I enjoy reading at school.", "I like books about animals.",
        "I often visit the library.", "I have two favourite books.",
        "We read one story together.", "I like the pictures.",
        "My favourite character is a rabbit.", "I also like poems.",
        "I read to my brother.", "We talk about the stories.",
        "I choose a book every week.", "I like new words.",
        "I can read short stories.", "I want to read another story tomorrow.",
        "Dừng luyện nói.",
    ]
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", tmp_path / "chat.sqlite")
    db.init_db()
    session = education_client.Session(require_lesson_scope=True)
    session.configure({"grade_scope":4,"ollama_enabled":False,"tutor_chat_enabled":False})
    session_id = session.sid
    stop = Event()
    monkeypatch.setattr(stop, "wait", lambda _: stop.is_set())
    remaining = iter(questions)
    wakes, deliveries = [], []

    def hear(slot, limit_ms, robot_id=None, *, wake=False):
        if wake:
            wakes.append(robot_id)
            return "Hello Mini"
        return next(remaining)

    def speak(slot, text, event):
        assert text
        deliveries.append("sdk_ack_confirmed")
        if len(deliveries)==len(questions):
            stop.set()
        return deliveries[-1]

    monkeypatch.setattr(service, "_slot_for_robot", lambda _: {"base_url":"mock","port":8770})
    monkeypatch.setattr(service, "_assistant_command_asr", hear)
    monkeypatch.setattr(service, "_assistant_play_wake_ack", lambda *_: True)
    monkeypatch.setattr(service, "_education_session", lambda _: session)
    monkeypatch.setattr(service, "speak_education_answer_delivery", speak)
    service._assistant_loop("test-twenty-turns", stop, start_without_wake=start_without_wake)

    history = session.display_history()
    assert history["session_id"] == session_id
    assert wakes == ([] if start_without_wake else ["test-twenty-turns"])
    assert len(history["messages"]) == 40
    assert [row["content"] for row in history["messages"][::2]] == questions
    assert [row["speech_status"] for row in history["messages"][1::2]] == deliveries
    assert all(row["speech_available"] for row in history["messages"][1::2])
