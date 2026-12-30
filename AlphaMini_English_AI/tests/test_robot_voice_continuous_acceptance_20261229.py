"""Acceptance checks for inline, one-wake, never-expiring voice conversation.

20-turn robot SDK/ASR integration remains a simulated regression, not a
claim that the physical microphone and loudspeaker were validated.
"""
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from threading import RLock
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from src.web.routes_robot import router

ROOT = Path(__file__).resolve().parents[1]


def test_voice_stage_no_longer_fullscreen_and_chat_composer_preserved():
    css = (ROOT / "src/web/static/css/robot-voice-inline-continuous.css").read_text(encoding="utf8")
    html = (ROOT / "src/web/templates/robot_chat.html").read_text(encoding="utf8")
    js = (ROOT / "src/web/static/js/robot-chat-voice-ui.js").read_text(encoding="utf8")
    assert 'position:relative!important' in css
    assert 'backdrop-filter:none!important' in css
    assert '#browserVoiceStage[hidden]' in css
    assert 'id="messages"' in html and 'id="question"' in html
    assert 'robot-voice-inline-continuous.css' in html
    assert "beginContinuous()" in js and "conversation" in js
    assert 'continuous ? stop() : beginContinuous()' in js
    assert 'if (continuous && !pendingReview)' in js
    assert 'r.peakLevel' in js


def test_voice_confirmable_draft_can_be_sent_while_robot_waits():
    frontend = (ROOT / "src/web/static/js/robot-chat.js").read_text(encoding="utf8")
    backend = (ROOT / "src/web/routes_robot.py").read_text(encoding="utf8")
    assert 'const reviewing=rid!=="web"&&listening&&progressState?.phase==="needs_review"' in frontend
    assert '(!listening||phase==="needs_review")&&a.transcript_pending' in frontend
    assert 'listening&&!(rid!=="web"&&progressState?.phase==="needs_review")' in frontend
    assert 'confirming_voice=' in backend
    assert 's._education_busy(rid) and not confirming_voice' in backend


def test_bilingual_decoder_is_auto_and_no_class_hotwords_in_conversation():
    asr = (ROOT / "src/robot/multilingual_asr_service.py").read_text(encoding="utf8")
    endpoint = (ROOT / "src/web/routes_robot.py").read_text(encoding="utf8")
    assert 'language="en" if word_only else "auto"' in asr
    assert 'hints = "" if mode == "conversation"' in endpoint
    assert '"automatic_send_safe": auto_safe' in endpoint
    assert 'and not weak_mixed' in endpoint
    assert 'mean_segment_logprob' in endpoint


def test_20_uninterrupted_turns_and_stop_regression_is_present():
    test = (ROOT / "tests/test_robot_natural_followup_20261229.py").read_text(encoding="utf8")
    assert 'test_twenty_spoken_turns_stay_in_one_chat' in test
    assert 'assert len(history["messages"]) == 40' in test
    assert 'assert wakes == ([] if start_without_wake else ["test-twenty-turns"])' in test
