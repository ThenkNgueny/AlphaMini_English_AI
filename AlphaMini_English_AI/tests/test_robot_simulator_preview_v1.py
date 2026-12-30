"""Robot speech preview is source-bound and needs no physical Alpha Mini.

Replay a saved assistant ID only: no arbitrary client text, no new QA, no SDK
and no claim of physical audio until the worker acknowledges real playback.
"""
from pathlib import Path
from types import SimpleNamespace
from threading import RLock
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from src.robot import education_client
from src.robot.chat_presentation import speech_projection
from src.robot.vietnamese_reply import NO_ANSWER, generate_vietnamese
from src.web import routes_robot as api


def local_request(path="/api/robot/education/preview-message"):
    return Request({
        "type": "http", "method": "POST", "scheme": "http", "path": path,
        "headers": [(b"host", b"127.0.0.1:8000"),
                    (b"content-type", b"application/json")],
        "client": ("127.0.0.1", 56123), "server": ("127.0.0.1", 8000),
    })


def verified_history(session="current-session"):
    answer = (
        '**Phạm vi tra cứu:** Lớp 3\n\n'
        'Từ “book”:\n'
        'Nghĩa tiếng Việt: quyển sách\n'
        'Nguồn: Trang PDF 11.'
    )
    return {
        "session_id": session,
        "messages": [
            {"id": 10, "role": "user", "content": "Từ book nghĩa là gì?"},
            {"id": 11, "role": "assistant", "content": answer,
             "meta": {"intent": "GET_WORD_MEANING", "evidence": [
                 {"subject": "source-1", "predicate": "source_book",
                  "object": "book", "graph": "urn:real-book"}
             ], "error": None}},
            {"id": 12, "role": "user", "content": "Học Unit 1 thế nào?"},
            {"id": 13, "role": "assistant", "content": "Mình chưa tìm thấy nguồn phù hợp.",
             "meta": {"intent": "GET_UNIT_INFO", "evidence": [], "error": None}},
        ]
    }


class FakeSession:
    def __init__(self, history):
        self.sid = "current-session"
        self.lock = RLock()
        self._history = history
        self.history_calls = 0

    def history(self):
        self.history_calls += 1
        return self._history

    def ask(self, *_):
        raise AssertionError("Preview must NOT start a new QA request")


def test_live_and_replayed_speech_use_identical_projection():
    history = verified_history()
    reply = history["messages"][1]
    meta = reply["meta"]
    result = {**meta, "answer_text": reply["content"]}
    display, spoken, telemetry = speech_projection(result, history["messages"][0]["content"])
    from src.robot.chat_presentation import display_text
    assert display == display_text(result, "Từ book nghĩa là gì?")
    assert (spoken, telemetry) == generate_vietnamese(result, display)
    assert spoken == "book."
    assert "Nguồn:" not in spoken


def test_preview_saved_assistant_does_not_call_sdk_or_model():
    session = FakeSession(verified_history())
    with (patch.object(api, "require_auth"),
          patch.object(api.s, "_education_id", return_value="web"),
          patch.object(api.s, "_education_session", return_value=session),
          patch.object(api, "_perform_education_tts",
                       side_effect=AssertionError("SDK forbidden"))):
        result = api.preview_message(
            api.ReplayChatMessage(robot_id="web", message_id=11),
            local_request())
    assert result["delivery"] == "browser_simulation_only"
    assert result["tts_status"] == "preview_only"
    assert result["session_id"] == session.sid
    assert result["spoken_text"] == "book."
    assert session.history_calls == 1


@pytest.mark.parametrize("message_id", [10, 12, 999])
def test_preview_rejects_user_messages_and_unowned_ids(message_id):
    session = FakeSession(verified_history())
    with (patch.object(api, "require_auth"),
          patch.object(api.s, "_education_id", return_value="web"),
          patch.object(api.s, "_education_session", return_value=session)):
        with pytest.raises(HTTPException) as exc:
            api.preview_message(api.ReplayChatMessage(robot_id="web",message_id=message_id),
                                local_request())
    assert exc.value.status_code == 404


def test_preview_does_not_publish_guess_when_evidence_is_missing():
    session = FakeSession(verified_history())
    with (patch.object(api, "require_auth"),
          patch.object(api.s, "_education_id", return_value="web"),
          patch.object(api.s, "_education_session", return_value=session)):
        result = api.preview_message(api.ReplayChatMessage(robot_id="web",message_id=13),
                                     local_request())
    assert result["spoken_text"] == ""
    assert result["tts_status"] == "display_only"
    assert result["spoken_telemetry"]["method"] == "vi_vocabulary_only_display"


def test_preview_rejects_stale_core_session():
    session = FakeSession(verified_history("stale-session"))
    with (patch.object(api, "require_auth"),
          patch.object(api.s, "_education_id", return_value="web"),
          patch.object(api.s, "_education_session", return_value=session)):
        with pytest.raises(HTTPException) as exc:
            api.preview_message(api.ReplayChatMessage(robot_id="web",message_id=11),
                                local_request())
    assert exc.value.status_code == 409


def test_preview_rejects_physical_robot_id():
    with (patch.object(api, "require_auth"),
          patch.object(api.s, "_education_id", return_value="connected-robot"),
          patch.object(api.s, "_education_session",
                       side_effect=AssertionError("must not access robot session"))):
        with pytest.raises(HTTPException) as exc:
            api.preview_message(
                api.ReplayChatMessage(robot_id="connected-robot",message_id=11),
                local_request())
    assert exc.value.status_code == 409


def test_sdk_replay_uses_the_same_short_speech_as_browser_preview():
    session = FakeSession(verified_history())
    original = api._saved_assistant_speech(session, 11)[0]
    with (patch.object(api, "require_auth"),
          patch.object(api.s, "_education_id", return_value="connected-robot"),
          patch.object(api.s, "_education_session", return_value=session),
          patch.object(api.s, "_education_busy", return_value=False),
          patch.object(api.s, "_slot_for_robot", return_value={"base_url": "http://worker"}),
          patch.object(api.s, "_assistant_update"),
          patch.object(api, "_perform_education_tts",
                       return_value={"tts_status":"sdk_ack_confirmed","tts_error":None}) as tts):
        result = api.speak_message(
            api.ReplayChatMessage(robot_id="connected-robot", message_id=11),
            local_request("/api/robot/education/speak-message"))
    assert result["spoken_text"] == original
    tts.assert_called_once_with("connected-robot", {"base_url":"http://worker"}, original)
    assert session.history_calls == 2  # One direct + one physical replay, no new QA.




def test_real_fastapi_simulator_endpoint_with_fake_session(monkeypatch):
    """HTTP route works without a real robot, no new QA and no worker calls."""
    from fastapi.testclient import TestClient
    from src.web.app import app
    session = FakeSession(verified_history())
    monkeypatch.setattr(api, "require_auth", lambda request: None)
    monkeypatch.setattr(api.s, "_education_id", lambda value: "web" if value=="web" else "physical")
    monkeypatch.setattr(api.s, "_education_session", lambda rid: session)
    with patch.object(api, "_perform_education_tts",
                      side_effect=AssertionError("Do not call physical TTS")):
        with TestClient(app, client=("127.0.0.1", 52525)) as client:
            res=client.post("/api/robot/education/preview-message",
                            json={"robot_id":"web","message_id":11},
                            headers={"host":"127.0.0.1:8000"})
            assert res.status_code==200,res.text
            body=res.json()
            assert body["delivery"]=="browser_simulation_only"
            assert body["tts_status"]=="preview_only"
            assert body["spoken_text"] == "book."
            forbidden=client.post("/api/robot/education/preview-message",
                                  json={"robot_id":"web","message_id":999},
                                  headers={"host":"127.0.0.1:8000"})
            assert forbidden.status_code==404
            physical=client.post("/api/robot/education/preview-message",
                                 json={"robot_id":"robot-id","message_id":11},
                                 headers={"host":"127.0.0.1:8000"})
            assert physical.status_code==409


def test_chat_and_speech_simulator_ui_contract():
    root = Path(__file__).resolve().parents[1]
    html = (root/"src/web/templates/robot_chat.html").read_text("utf8")
    js = (root/"src/web/static/js/robot-chat.js").read_text("utf8")
    tts = (root/"src/web/static/js/robot-tts-simulator.js").read_text("utf8")
    for identifier in ["simulatorPanel","simulatorText","simulatorPlay",
                       "simulatorStop","simulatorVoice","simulatorRate",
                       "simulatorAutoplay","simulatorStatus"]:
        assert f'id="{identifier}"' in html
    assert "/api/robot/education/preview-message" in js
    assert "window.AlphaMiniRobotSimulator?.play()" in js
    assert 'delivery!=="browser_simulation_only"' in js
    assert 'speechSynthesis' in tts and "SpeechSynthesisUtterance" in tts
    assert "s._assistant_update" not in tts
