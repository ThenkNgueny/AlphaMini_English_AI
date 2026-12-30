"""Bilingual voice preview is acoustic and original-preserving, not Unit-coded."""
from threading import RLock
from types import SimpleNamespace
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from src.web.routes_robot import router

PCM={"Content-Type":"application/x-alphamini-pcm"}
ENDPOINT="/api/robot/education/browser-transcript?mode=conversation"


def _request(mocked):
    app=FastAPI()
    app.include_router(router)
    e=SimpleNamespace(scope={"grade_scope":4,"unit_scope":7},lock=RLock())
    with (patch("src.robot.service.start_runtime"),
          patch("src.robot.service._auth_required",return_value=False),
          patch("src.robot.service._education_session",return_value=e),
          patch("src.robot.asr_context.scoped_asr_hotwords",side_effect=AssertionError("no Unit-biased hotwords")),
          patch("src.robot.voice_runtime.transcribe_browser_pcm",return_value=mocked) as decode,
          TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50001)) as client):
        r=client.post(ENDPOINT,content=b"\0"*6400,headers=PCM)
    return r,decode


def test_verified_mixed_phrase_keeps_exact_words_no_hardcoding():
    source={"ok":True,"text":"Cho em meaning của bicycle là gì?","language":"vi",
            "language_probability":0.91,"mean_segment_logprob":-0.25,
            "mixed_candidate":"corroborated_vi_decode"}
    response,decode=_request(source)
    assert response.status_code==200, response.text
    j=response.json()
    assert j["text"]==source["text"]
    assert j["automatic_send_safe"] is True
    assert j["review_required"] is True  # manual preview may always request review
    decode.assert_called_once_with(b"\0"*6400,"")


def test_uncertain_english_slot_is_not_substituted_or_autosent():
    source={"ok":True,"text":"Lấy từ vựng lúc bảy dung nít sáu","language":"vi",
            "language_probability":0.86,"mean_segment_logprob":-0.32,
            "mixed_candidate":"lexical_slot_needs_review"}
    response,_=_request(source)
    j=response.json()
    assert j["text"]==source["text"]
    assert j["automatic_send_safe"] is False


def test_low_acoustic_confidence_forces_review():
    source={"ok":True,"text":"Do you know this?","language":"en",
            "language_probability":0.53,"mean_segment_logprob":-1.05}
    response,_=_request(source)
    j=response.json()
    assert j["automatic_send_safe"] is False
    assert j["text"]==source["text"]
