
from threading import RLock
from types import SimpleNamespace
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from src.robot.asr_context import scoped_asr_hotwords
from src.web.routes_robot import router, VoiceOptions

PATH = "/api/robot/education/browser-transcript"
PCM = {"Content-Type": "application/x-alphamini-pcm"}


def client():
    app = FastAPI()
    app.include_router(router)
    return TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000))


def test_browser_preview_preserves_mixed_text_without_chat_turn():
    e = SimpleNamespace(scope={"grade_scope": 6, "unit_scope": 1}, lock=RLock())
    with (patch("src.robot.service.start_runtime"),
          patch("src.robot.service._auth_required", return_value=False),
          patch("src.robot.service._education_session", return_value=e) as session,
          patch("src.robot.asr_context.scoped_asr_hotwords", return_value="boarding school, favourite"),
          patch("src.robot.voice_runtime.transcribe_browser_pcm",
                return_value={"ok": True, "text": "Tu boarding school nghia la gi?", "language": "vi"}) as decode):
        audio = b"\x00" * 6400
        response = client().post(PATH, content=audio, headers=PCM)
        assert response.status_code == 200
        assert response.json() == {"ok": True, "text": "Tu boarding school nghia la gi?",
                                   "language": "vi", "audio_source": "browser_mic_pcm", "review_required": True,
                                   "automatic_send_safe": False, "language_probability": 0.0,
                                   "mean_segment_logprob": None}
        session.assert_called_once_with("web")
        decode.assert_called_once_with(audio, "boarding school, favourite")


def test_audio_bounds_and_ordinary_access_controls():
    with (patch("src.robot.service.start_runtime"),
          patch("src.robot.service._auth_required", return_value=False) as auth,
          patch("src.robot.service._auth_validate", return_value=False),
          patch("src.robot.voice_runtime.transcribe_browser_pcm",
                return_value={"ok": True, "text": "What does book mean?", "language": "en"}) as decode):
        c = client()
        assert c.post(PATH, content=b"x" * 6399, headers=PCM).status_code == 413
        assert c.post(PATH, content=b"x" * 960002, headers=PCM).status_code == 413
        assert c.post(PATH, json={"text": "fake"}).status_code == 415
        auth.return_value = True
        assert c.post(PATH, content=b"x" * 6400,
                      headers={**PCM, "Origin": "http://localhost:8001"}).status_code == 403
        decode.assert_not_called()
        assert c.post(PATH, content=b"x" * 6400, headers=PCM).status_code == 200
        decode.assert_called_once()


def test_no_hint_without_book_unit():
    assert not scoped_asr_hotwords({"grade_scope": 6})
    assert not scoped_asr_hotwords({"grade_scope": 6, "unit_scope": 1, "library_source": "selected"})
    assert not scoped_asr_hotwords({"grade_scope": 6, "unit_scope": 1, "all_grades": True})
    assert VoiceOptions().language == "auto"


def test_preview_carries_both_transcripts_and_hold_reason():
    e = SimpleNamespace(scope={"grade_scope":6,"unit_scope":1},lock=RLock())
    p = {"ok":True,"text":"Từ book có nghĩa là gì?","language":"vi",
         "mixed_candidate":"acoustic_english_slot","mixed_original":"Từ bút có nghĩa là gì?"}
    with (patch("src.robot.service.start_runtime"),
          patch("src.robot.service._auth_required",return_value=False),
          patch("src.robot.service._education_session",return_value=e),
          patch("src.robot.asr_context.scoped_asr_hotwords",return_value="television, viewer"),
          patch("src.robot.voice_runtime.transcribe_browser_pcm",return_value=p)):
        d=client().post(PATH,content=b"\\x00"*6400,headers=PCM).json()
        assert d["review_required"] and d["text"]==p["text"]
        assert d["mixed_original"]==p["mixed_original"]


def test_native_does_not_submit_unresolved_mixed_word():
    from src.robot.service import _assistant_asr_review_reason
    diag = {"capture_phase":"question","requested_language":"auto","mean_segment_logprob":-.20}
    with patch("src.robot.service._assistant_status",return_value={"asr_diagnostics":diag}):
        assert _assistant_asr_review_reason("demo","Từ bút có nghĩa là gì?")
        assert not _assistant_asr_review_reason("demo","Từ book có nghĩa là gì?")
        assert _assistant_asr_review_reason("demo","Từ có nghĩa là gì?")
        assert _assistant_asr_review_reason("demo","tư bút có nghĩa là gì?")
        assert _assistant_asr_review_reason("demo","cho em hỏi từ bức công niên là gì ạ?")
        assert not _assistant_asr_review_reason("demo","What does book mean?")


def test_explicit_english_word_retry_is_short_unprompted_and_preview_only():
    e = SimpleNamespace(scope={"grade_scope":6,"unit_scope":1},lock=RLock())
    with (patch("src.robot.service.start_runtime"),
          patch("src.robot.service._auth_required",return_value=False),
          patch("src.robot.service._education_session",return_value=e) as session,
          patch("src.robot.asr_context.scoped_asr_hotwords") as hints,
          patch("src.robot.voice_runtime.transcribe_browser_pcm",
                return_value={"ok":True,"text":"garden","language":"en"}) as decode,
          patch("src.robot.education_client.Session.ask",create=True) as chat_submit):
        c=client()
        audio=bytes(6400)
        resp=c.post(PATH+"?mode=english-word",content=audio,headers=PCM)
        assert resp.status_code == 200
        assert resp.json()["text"] == "garden"
        assert resp.json()["review_required"] is True
        decode.assert_called_once_with(audio,"",english_word_only=True)
        hints.assert_not_called()
        session.assert_not_called()
        chat_submit.assert_not_called()
        assert c.post(PATH+"?mode=english-word",content=bytes(384002),headers=PCM).status_code==413
        assert c.post(PATH+"?mode=anything-else",content=audio,headers=PCM).status_code==422

def test_preview_returns_raw_transcript_separately_from_bounded_suggestion():
    e=SimpleNamespace(scope={},lock=RLock())
    raw="Tự Orange Đọc thế nào à?"
    with (patch("src.robot.service.start_runtime"),
          patch("src.robot.service._auth_required",return_value=False),
          patch("src.robot.service._education_session",return_value=e),
          patch("src.robot.voice_runtime.transcribe_browser_pcm",
                return_value={"ok":True,"text":raw,"language":"vi"})):
        r=client().post(PATH,content=bytes(6400),headers=PCM).json()
        assert r["text"]==raw and r["review_required"] is True
        assert r["lexical_review"]["original_text"]==raw
        assert r["lexical_review"]["suggested_text"]=="Từ orange đọc thế nào?"
