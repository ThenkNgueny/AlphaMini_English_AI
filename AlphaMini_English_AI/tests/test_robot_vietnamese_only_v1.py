"""Robot multilingual recognition, fixed wake word, and grounded Q&A contract.

This test file never starts a physical microphone or sends TTS.
"""
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from src.robot import service as s
from src.robot import education_client as ec
from src.robot.vietnamese_reply import generate_vietnamese, NO_ANSWER, ON_SCREEN
from src.web.routes_robot import VoiceOptions


def test_mixed_default_and_explicit_single_language_options():
    assert VoiceOptions().language == "auto"
    for code in ("auto", "vi", "en"):
        assert VoiceOptions(language=code).language == code
    with pytest.raises(ValidationError):
        VoiceOptions(language="fr")


@pytest.mark.parametrize("language,wake,expected", [
    ("vi", False, "vi"), ("en", False, "en"),
    ("auto", False, "auto"), ("vi", True, "en"), ("auto", True, "en"),
])
def test_sdk_honors_question_language_but_preserves_fixed_english_wake(language, wake, expected):
    with (patch.object(s, "ALPHA_MULTILINGUAL_ASR_ENABLED", True),
          patch.object(s, "_assistant_update"),
          patch.object(s, "_assistant_status", return_value={"asr_language": language}),
          patch.object(s, "_education_session") as session,
          patch("src.robot.asr_context.scoped_asr_hotwords", return_value=""),
          patch.object(s, "worker_request_at",
                       return_value={"ok": True, "text": ""}) as worker):
        s._assistant_command_asr(
            {"base_url": "http://test-worker"}, 3000, "test-robot", wake=wake
        )
    sent = worker.call_args.kwargs["payload"]
    assert sent["language"] == expected
    assert sent["wake_only"] is wake
    if wake:
        assert sent["hotwords"] == "" and sent["initial_prompt"] == ""


@pytest.mark.parametrize("heard,expected", [
    ("Hello Mini", ""),
    ("HELLO MINI!", ""),
    ("Helo Mini", ""),
    ("Hello Minnie", ""),
    ("Hello", None),
    ("Chào Mini", None),
    ("Xin chào Mini", None),
    ("Chào mọi người", None),
    ("Hey Mini", None),
    ("Tôi đang học", None),
])
def test_vietnamese_wake_strict_and_safe(heard, expected):
    assert s._assistant_extract_after_wake(heard, "hello mini") == expected


def test_configured_wake_phrase_and_question_default_are_distinct():
    assert s.ASSISTANT_DEFAULTS["wake_word"] == "hello mini"
    assert s.ASSISTANT_DEFAULTS["asr_language"] == "auto"


def test_vietnamese_speech_uses_core_verified_meaning_without_translation():
    result = {
        "answer_text": "Từ book có nghĩa là quyển sách.",
        "evidence": [{"subject": "lesson/word/book", "predicate": "meaning", "object": "quyển sách"}],
        "intent": "GET_WORD_MEANING",
    }
    text, meta = generate_vietnamese(result, "Từ book có nghĩa là quyển sách.")
    assert text == "book."
    assert meta["language"] == "en"
    assert meta["method"] == "vi_grounded_glossary_meaning"


def test_do_not_guess_translation_from_unverified_english_only_answer():
    result = {"answer_text": "Book is a common noun.",
              "evidence": [{"subject": "x", "object": "Book is a common noun."}]}
    text, meta = generate_vietnamese(result, "Book is a common noun.")
    assert text == ""
    assert meta["language"] == "vi"


def test_no_evidence_gets_safe_vietnamese_response():
    text, meta = generate_vietnamese({"answer_text": "book means something", "evidence": []}, "English")
    assert text == ""
    assert meta["language"] == "vi"


def test_technical_labels_not_read_aloud():
    result = {
        "evidence": [{"subject": "verified"}],
        "answer_text": "Từ book có nghĩa là sách.",
    }
    text, meta = generate_vietnamese(result,
        "SourceBlock OCR chưa kiểm định\nTừ book có nghĩa là sách.\nTừ book trong bảng từ vựng.")
    assert "SourceBlock" not in text
    assert "OCR" not in text
    assert text == ""  # Intent unspecified: cannot infer teachable vocabulary from prose.


def test_robot_session_ask_uses_grounded_vietnamese_explanation():
    session = ec.Session()
    core = {
        "session_id": session.sid,
        "answer_text": "Từ book có nghĩa là quyển sách.",
        "evidence": [{"subject": "lesson/book", "object": "quyển sách"}],
        "intent": "GET_WORD_MEANING",
    }
    with patch.object(ec, "request", return_value=core),          patch("src.robot.chat_presentation.display_text",
               return_value="Từ book có nghĩa là quyển sách."):
        result = session.ask("Từ book có nghĩa là gì?")
    assert result["spoken_text"] == "book."
    assert result["display_text"] == "Từ book có nghĩa là quyển sách."
    assert result["spoken_telemetry"]["language"] == "en"


def test_voice_ui_defaults_to_auto_and_keeps_single_language_choices():
    root = Path(__file__).resolve().parents[1]
    html = (root / "src/web/templates/robot_chat.html").read_text(encoding="utf-8")
    js = (root / "src/web/static/js/robot-chat.js").read_text(encoding="utf-8")
    assert '<select id="asrLanguage">' in html
    assert all(f'<option value="{code}">' in html for code in ("auto", "vi", "en"))
    assert "Bật Hello Mini" in html and 'id="start"' in html
    assert 'language:$("asrLanguage").value' in js
    assert '$("asrLanguage").value="auto"' in js
    assert "Hello Mini" in js
    assert "/static/js/robot-chat.js?v=" in html  # cache revision changes with UI releases


def test_robot_wake_ack_text_is_vietnamese_not_english():
    slot = {"base_url": "http://worker"}
    with patch.object(s, "worker_request_at",
                      return_value={"sequence": 1}) as worker,          patch.object(s, "_assistant_wait_for_tts_completion",
                      return_value=True) as ack:
        import threading
        assert s._assistant_play_wake_ack(slot, threading.Event())
    assert worker.call_args.kwargs["payload"]["text"] == "Mình đang nghe đây."
    assert worker.call_args.args[1] == "/api/tts"
    ack.assert_called_once()


def test_real_core_glossary_view_speaks_one_concise_vietnamese_definition():
    result = {
        "intent": "GET_WORD_MEANING",
        "evidence": [{"subject": "word/book", "object": "quyển sách"}],
    }
    display = ("Từ “book”:\n"
               "• Lớp 1, tập 1, trang PDF 74 (Unit 1):\n"
               "Nghĩa tiếng Việt: quyển sách\n"
               "• Lớp 3, tập 1:\n"
               "Nghĩa tiếng Việt: quyển sách")
    spoken, meta = generate_vietnamese(result, display)
    assert spoken == "book."
    assert meta["method"] == "vi_grounded_glossary_meaning"
