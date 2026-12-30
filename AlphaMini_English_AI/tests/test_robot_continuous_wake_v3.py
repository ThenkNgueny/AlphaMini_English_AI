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


def test_follow_up_uses_same_qa_session_without_another_wake():
    event = Event()
    e = MagicMock(sid="study-session", lock=RLock())
    e.ask.return_value = {
        "answer_text": "Mình luyện tiếp nhé.",
        "spoken_text": "Mình luyện tiếp nhé.",
        "route": "local_tutor_conversation",
        "coverage": {"tutor_mode": "practice"},
    }

    def play(*args):
        if e.ask.call_count == 2:
            event.set()
        return True

    with (patch.object(s, "_slot_for_robot", return_value={"base_url": "mock-sdk", "port": 8770}),
          patch.object(s, "_assistant_command_asr", side_effect=[
              "Hello Mini", "Mình muốn luyện nói tiếng Anh", "Em thích chơi bóng đá với các bạn.",
          ]) as asr,
          patch.object(s, "_assistant_play_wake_ack", return_value=True) as wake_ack,
          patch.object(s, "_education_session", return_value=e),
          patch.object(s, "speak_education_answer", side_effect=play) as speaker,
          patch.object(s, "_assistant_update") as update):
        s._assistant_loop("test-follow-up", event)

    wake_ack.assert_called_once()
    assert speaker.call_count == 2
    assert [call.kwargs.get("wake", False) for call in asr.call_args_list] == [True, False, False]
    assert [call.args[0] for call in e.ask.call_args_list] == [
        "Mình muốn luyện nói tiếng Anh", "Em thích chơi bóng đá với các bạn.",
    ]
    assert any(call.kwargs.get("follow_up_listening") for call in update.call_args_list)


def test_follow_up_silence_expires_without_calling_qa():
    slot = {"base_url": "mock-sdk"}
    with (patch.object(s.time, "monotonic", side_effect=[10.0, 10.0, 18.1]),
          patch.object(s, "_assistant_window_ms", return_value=12000),
          patch.object(s, "_assistant_command_asr", return_value="") as asr,
          patch.object(s, "_assistant_update")):
        result = s._assistant_wait_for_question(slot, "test-follow-up", Event(), follow_up=True)
    assert result == ""
    asr.assert_called_once_with(slot, 8000, robot_id="test-follow-up")


def test_immediate_conversation_asks_for_one_spoken_retry():
    event = Event()
    e = MagicMock(sid="study-session", lock=RLock())
    e.ask.return_value = {
        "answer_text": "Mình luyện nói nhé.",
        "spoken_text": "What do you like to do after school?",
        "route": "local_tutor_conversation",
        "coverage": {"tutor_mode": "practice"},
    }
    spoken = []

    def play(slot, text, stop_event):
        spoken.append(text)
        if len(spoken) == 2:
            event.set()
        return "sdk_ack_confirmed"

    with (patch.object(s, "_slot_for_robot", return_value={"base_url": "mock-sdk", "port": 8770}),
          patch.object(s, "_assistant_command_asr", side_effect=[
              "Lấy đứa phật trong phim", "Mình muốn luyện nói tiếng Anh.",
          ]) as asr,
          patch.object(s, "_assistant_play_wake_ack") as wake_ack,
          patch.object(s, "_education_session", return_value=e),
          patch.object(s, "speak_education_answer_delivery", side_effect=play),
          patch.object(s, "_assistant_update")):
        s._assistant_loop("test-direct-retry", event, start_without_wake=True)
    wake_ack.assert_not_called()
    assert all(not call.kwargs.get("wake") for call in asr.call_args_list)
    e.ask.assert_called_once_with("Mình muốn luyện nói tiếng Anh.")
    assert spoken == [
        "Mình chưa nghe rõ. Bạn nói lại nhé.", "What do you like to do after school?",
    ]


def test_stopping_the_same_capture_twice_sends_one_sdk_stop(monkeypatch):
    rid = "test-repeat-stop"
    event = Event()
    monkeypatch.setattr(s, "_assistant_stop_events", {rid: event})
    monkeypatch.setattr(s, "_assistant_threads", {})
    monkeypatch.setattr(s, "_assistant_sessions", {rid: {"phase": "listening_command", "running": True}})
    with (patch.object(s, "_slot_for_robot", return_value={"base_url": "mock-sdk"}),
          patch.object(s, "worker_request_at") as worker,
          patch.object(s, "_assistant_update"),
          patch.object(s, "_assistant_status")):
        s._assistant_stop(rid)
        s._assistant_stop(rid)
    assert event.is_set()
    worker.assert_called_once_with("mock-sdk", "/api/speech/stop", method="POST", payload={}, timeout=4)


def test_conversation_stays_active_after_silence_until_explicit_stop():
    event = Event()
    e = MagicMock(sid="study-session", lock=RLock())
    e.ask.return_value = {"answer_text": "Mình nghe đây.", "spoken_text": "Mình nghe đây."}
    heard = iter(["Chào bạn", "", ""])
    def hear(*args, **kwargs):
        phrase = next(heard)
        if phrase == "" and hear.calls == 2:
            event.set()  # Operator presses Stop after one silent gap.
        hear.calls += 1
        return phrase
    hear.calls = 0
    with (patch.object(s, "_slot_for_robot", return_value={"base_url": "mock-sdk", "port": 8770}),
          patch.object(s, "_assistant_wait_for_question", side_effect=hear) as listen,
          patch.object(s, "_assistant_play_wake_ack") as wake_ack,
          patch.object(s, "_education_session", return_value=e),
          patch.object(s, "speak_education_answer_delivery", return_value="sdk_ack_confirmed"),
          patch.object(s, "_assistant_update")):
        s._assistant_loop("test-direct-silence", event, start_without_wake=True)
    wake_ack.assert_not_called()
    e.ask.assert_called_once_with("Chào bạn")
    assert event.is_set()
    assert [call.kwargs["follow_up"] for call in listen.call_args_list] == [False, False, False]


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
    assert '/static/js/robot-chat.js?' in html
    assert "follow_up_listening" in js and "Bạn có thể hỏi tiếp ngay" in js
    assert 'await api(robotPath("start"),{language:$("asrLanguage").value})' in js


def test_unconfirmed_wake_ack_never_reopens_microphone():
    event = Event()
    with (patch.object(s, "_slot_for_robot", return_value={"base_url": "mock-sdk"}),
          patch.object(s, "_assistant_command_asr", return_value="Hello Mini"),
          patch.object(s, "_assistant_play_wake_ack", return_value=False),
          patch.object(s, "_assistant_wait_for_question") as listen,
          patch.object(s, "_assistant_update") as update):
        s._assistant_loop("test-unconfirmed-wake", event)
    listen.assert_not_called()
    assert any("chưa xác nhận" in str(c.kwargs.get("last_error")).lower()
               for c in update.call_args_list)


def test_unconfirmed_retry_prompt_keeps_transcript_without_rearming():
    event = Event()
    with (patch.object(s, "_slot_for_robot", return_value={"base_url": "mock-sdk"}),
          patch.object(s, "_assistant_wait_for_question", return_value="Lấy đứa phật trong phim") as listen,
          patch.object(s, "_assistant_collect_command", side_effect=lambda slot, command, *a, **kw: command),
          patch.object(s, "_assistant_asr_review_reason", return_value="weak audio"),
          patch.object(s, "speak_education_answer_delivery", return_value="delivery_unconfirmed"),
          patch.object(s, "_assistant_wait_for_review_resolution") as review,
          patch.object(s, "_education_session") as education,
          patch.object(s, "_assistant_update") as update):
        s._assistant_loop("test-unconfirmed-retry", event, start_without_wake=True)
    listen.assert_called_once()
    review.assert_not_called()
    education.assert_not_called()
    assert any(c.kwargs.get("transcript_pending") == "Lấy đứa phật trong phim"
               for c in update.call_args_list)
    assert any(c.kwargs.get("last_tts_status") == "delivery_unconfirmed"
               for c in update.call_args_list)
