"""Indefinite operator-controlled Alpha Mini listening with bounded SDK clips.

The hardware records finite PCM files; the assistant *session* is not timed.
These tests never open any physical microphone, run the LLM or move the robot.
"""
from threading import Event, RLock
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.robot import service as s


def test_wait_for_first_question_ignores_multiple_silent_sdk_windows():
    slot = {"base_url": "mock-sdk", "port": 8770}
    event = Event()
    updates = []
    with (patch.object(s, "_assistant_command_asr",
                       side_effect=["", "", "", "What is a hobby?"]) as asr,
          patch.object(s, "_assistant_window_ms", return_value=3000),
          patch.object(s, "_assistant_update", side_effect=lambda rid, **data: updates.append(data))):
        question = s._assistant_wait_for_question(slot, "test-robot", event)
    assert question == "What is a hobby?"
    assert asr.call_count == 4
    assert all(call.kwargs.get("wake") is not True for call in asr.call_args_list)
    assert updates[-1]["capture_mode"] == "continuous"
    assert not event.is_set()


def test_stop_is_only_way_to_end_silent_listening_without_answer():
    slot = {"base_url": "mock-sdk", "port": 8770}
    event = Event()

    def silent_clip(*args, **kwargs):
        event.set()
        return ""

    with (patch.object(s, "_assistant_command_asr", side_effect=silent_clip) as asr,
          patch.object(s, "_assistant_update")):
        result = s._assistant_wait_for_question(slot, "test-robot", event)
    assert result == ""
    asr.assert_called_once()


def test_hello_mini_waits_for_wake_word_after_silent_and_unrelated_audio():
    event = Event()

    def wake_ack(slot, stop_event):
        # Once detected, stop before QA/mic calls; this test only tests wake.
        stop_event.set()
        return False

    with (patch.object(s, "_slot_for_robot", return_value={"base_url": "mock-sdk", "port": 8770}),
          patch.object(s, "_assistant_command_asr", side_effect=["", "Chào mọi người", "", "Hello Mini"]) as asr,
          patch.object(s, "_assistant_play_wake_ack", side_effect=wake_ack) as ack,
          patch.object(s, "_assistant_update")):
        s._assistant_loop("test-robot", event)
    assert asr.call_count == 4
    assert all(c.kwargs.get("wake") is True for c in asr.call_args_list)
    ack.assert_called_once()
    assert event.is_set()


def test_after_wake_robot_automatically_waits_for_question_and_answers():
    event = Event()
    e = MagicMock()
    e.sid = "study-session"
    e.lock = RLock()
    e.ask.return_value = {
        "answer_text": "Book có nghĩa là quyển sách.",
        "spoken_text": "Book means a thing you read.",
    }

    def speak_and_stop(*args):
        event.set()
        return True

    with (patch.object(s, "_slot_for_robot", return_value={"base_url": "mock-sdk", "port": 8770}),
          patch.object(s, "_assistant_command_asr", side_effect=[
              "Hello Mini", "", "", "Từ book nghĩa là gì?"]) as asr,
          patch.object(s, "_assistant_play_wake_ack", return_value=True) as wake_ack,
          patch.object(s, "_education_session", return_value=e),
          patch.object(s, "speak_education_answer", side_effect=speak_and_stop) as speaker,
          patch.object(s, "_assistant_update")):
        s._assistant_loop("test-robot", event)
    assert asr.call_count == 4
    assert asr.call_args_list[0].kwargs["wake"] is True
    assert all(c.kwargs.get("wake") is not True for c in asr.call_args_list[1:])
    wake_ack.assert_called_once()
    e.ask.assert_called_once_with("Từ book nghĩa là gì?")
    speaker.assert_called_once()
    assert event.is_set()


def test_direct_listen_does_not_end_while_waiting_for_voice():
    event = Event()
    e = MagicMock()
    e.lock = RLock()

    with (patch.object(s, "_slot_for_robot", return_value={"base_url": "mock-sdk", "port": 8770}),
          patch.object(s, "_assistant_command_asr", side_effect=[
              "", "", "What is a noun?"]) as asr,
          patch.object(s, "_assistant_status", return_value={"review_transcript": True}),
          patch.object(s, "_assistant_update") as update,
          patch.object(s, "_education_session", return_value=e)):
        s._assistant_single_turn("test-direct", event)
    assert asr.call_count == 3
    assert any(call.kwargs.get("transcript_pending") == "What is a noun?"
               for call in update.call_args_list)
    e.ask.assert_not_called()


def test_ui_has_no_forced_listen_seconds_or_countdown_in_continuous_mode():
    root = Path(__file__).resolve().parents[1]
    html = (root / "src/web/templates/robot_chat.html").read_text(encoding="utf-8")
    js = (root / "src/web/static/js/robot-chat.js").read_text(encoding="utf-8")
    assert 'id="listenSeconds"' not in html
    assert "listenSeconds" not in js
    assert 'const continuous=a.capture_mode==="continuous"' in js
    assert 'a.capture_mode==="continuous"' in js
    assert 'Không giới hạn' in js
    assert "Luôn chờ từ khóa Hello Mini" in js
    assert "robot-chat.js?v=student-rework-20261209" in html
