"""Student-safe TTS preview and replay: no robot SDK or network needed."""
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import Request

from src.robot import service as s
from src.web import routes_robot as api


def request():
    return Request({
        "type": "http", "method": "POST", "scheme": "http",
        "path": "/api/robot/education/speak-last",
        "headers": [(b"host", b"127.0.0.1:8000"),
                    (b"content-type", b"application/json")],
        "client": ("127.0.0.1", 46000),
        "server": ("127.0.0.1", 8000),
    })


def test_confirmed_tts_updates_state():
    updates = []
    with (patch.object(s, "_assistant_update", side_effect=lambda rid, **kw: updates.append(kw)),
          patch.object(s, "speak_education_answer", return_value=True)):
        result = api._perform_education_tts("robot", {"base_url": "http://worker"}, "Hello!")
    assert result == {"tts_status": "sdk_ack_confirmed", "tts_error": None}
    assert updates[-1]["last_tts_status"] == "sdk_ack_confirmed"
    assert updates[-1]["phase"] == "idle"


def test_failed_sdk_tts_reports_reason_instead_of_preview_success():
    updates = []
    metrics = {"last_command": {"name": "tts", "result": False}}
    with (patch.object(s, "_assistant_update", side_effect=lambda rid, **kw: updates.append(kw)),
          patch.object(s, "speak_education_answer", return_value=False),
          patch.object(s, "worker_request_at", return_value=metrics)):
        result = api._perform_education_tts("robot", {"base_url": "http://worker"}, "Hello!")
    assert result["tts_status"] == "completion_unconfirmed"
    assert "không thành công" in result["tts_error"]
    assert updates[-1]["last_tts_error"] == result["tts_error"]


def test_sdk_exception_is_retained_for_user():
    with (patch.object(s, "_assistant_update"),
          patch.object(s, "speak_education_answer", side_effect=TimeoutError("SDK timeout"))):
        result = api._perform_education_tts("robot", {}, "Hello!")
    assert result["tts_status"] == "error"
    assert "SDK timeout" in result["tts_error"]


def test_replay_saved_speech_does_not_query_kb_again():
    wordlist = (
        "**Unit 2 – At school** (Trong trường) — Lớp 4, tập 1\n"
        "**Từ vựng trong Wordlist của Unit:**\n"
        "- **fox** — con cáo\n"
    )
    e = SimpleNamespace(
        lock=threading.RLock(), sid="session-one",
        history=lambda: {"session_id": "session-one", "messages": [
            {"role": "assistant", "content": wordlist,
             "meta": {"intent": "GET_UNIT_INFO", "evidence": [{"predicate": "source_pdf"}]}}
        ]},
    )
    with (patch.object(api, "require_auth"),
          patch.object(s, "_education_id", return_value="robot"),
          patch.object(s, "_education_session", return_value=e),
          patch.object(s, "_education_busy", return_value=False),
          patch.object(s, "_slot_for_robot", return_value={"base_url": "http://worker"}),
          patch.object(s, "_assistant_status", return_value={
              "education_session_id": "session-one", "last_spoken_text": "fox."}),
          patch.object(api, "_perform_education_tts", return_value={
              "tts_status": "sdk_ack_confirmed", "tts_error": None}) as speak):
        result = api.speak_last(api.RobotId(robot_id="robot"), request())
    assert result["spoken_text"] == "fox."
    speak.assert_called_once_with("robot", {"base_url": "http://worker"}, "fox.")


def test_replay_rejects_cached_grammar_from_older_runtime():
    e = SimpleNamespace(
        lock=threading.RLock(), sid="session-one",
        history=lambda: {"session_id": "session-one", "messages": [
            {"role": "assistant", "content": "**Ngữ pháp:** Present Simple.",
             "meta": {"intent": "GET_GRAMMAR", "evidence": [{"predicate": "source_pdf"}]}}
        ]},
    )
    with (patch.object(api, "require_auth"),
          patch.object(s, "_education_id", return_value="robot"),
          patch.object(s, "_education_session", return_value=e),
          patch.object(s, "_education_busy", return_value=False),
          patch.object(s, "_slot_for_robot", return_value={"base_url": "http://worker"}),
          patch.object(s, "_assistant_status", return_value={
              "education_session_id": "session-one", "last_spoken_text": "Present Simple."}),
          patch.object(api, "_perform_education_tts") as speak):
        try:
            api.speak_last(api.RobotId(robot_id="robot"), request())
            assert False, "Cached grammar must not reach the SDK"
        except HTTPException as exc:
            assert exc.status_code == 409
    speak.assert_not_called()


def test_replay_rejects_stale_session():
    e = SimpleNamespace(lock=threading.RLock(), sid="new-session")
    with (patch.object(api, "require_auth"),
          patch.object(s, "_education_id", return_value="robot"),
          patch.object(s, "_education_session", return_value=e),
          patch.object(s, "_education_busy", return_value=False),
          patch.object(s, "_slot_for_robot", return_value={"base_url": "http://worker"}),
          patch.object(s, "_assistant_status", return_value={
              "education_session_id": "old-session", "last_spoken_text": "Old answer!"}),
          patch.object(api, "_perform_education_tts") as speak):
        try:
            api.speak_last(api.RobotId(robot_id="robot"), request())
            assert False, "Expected stale-session refusal"
        except HTTPException as exc:
            assert exc.status_code == 409
    speak.assert_not_called()


def test_robot_chat_preview_is_not_physical_playback_claim():
    root = Path(__file__).resolve().parents[1]
    js = (root / "src/web/static/js/robot-chat.js").read_text(encoding="utf-8")
    template = (root / "src/web/templates/robot_chat.html").read_text(encoding="utf-8")
    assert 'sdk_ack_confirmed:"SDK đã xác nhận phát lời nói:' in js
    assert 'not_requested:"Lời nói dự kiến (chưa gửi tới robot):' in js
    assert 'id="repeatSpeech"' in template
    assert '/api/robot/education/speak-last' in js
    assert 'textContent="Robot: "+(result.spoken_text||"")' not in js
