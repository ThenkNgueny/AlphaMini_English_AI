"""P1/P2/P3: grounded Vietnamese robot speech and state contracts."""
import hashlib
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from src.robot import service as s
from src.robot.chat_presentation import speech_projection
from src.robot.education_client import speech_chunks
from src.robot.vietnamese_reply import ON_SCREEN
from src.web import routes_robot as route


def _result(answer, intent="GET_WORD_MEANING", evidence=None):
    return {
        "answer_text": answer,
        "intent": intent,
        "evidence": [{"source_block": "trusted-pdf-source"}] if evidence is None else evidence,
    }


def test_current_source_footer_is_never_read_aloud():
    answer = (
        "**Từ “employ”**\n\n"
        "**Nghĩa tiếng Việt:** tuyển dụng\n"
        "**Phiên âm IPA:** /ɪmˈplɔɪ/\n\n"
        "*Một số giá trị được đối chiếu bằng ảnh Wordlist PDF gốc; "
        "chưa qua giáo viên duyệt Gold độc lập.*\n\n"
        "**Nguồn:**\n- Global Success — Lớp 12, tập 1, "
        "Unit 5 – The world of work (trang PDF 150)."
    )
    result = _result(answer)
    displayed, spoken, meta = speech_projection(result, "employ có nghĩa là gì")
    assert "Nghĩa tiếng Việt: tuyển dụng" in displayed
    assert spoken == "employ."
    assert "Gold" not in spoken and "PDF" not in spoken and "Nguồn" not in spoken
    assert meta["method"] == "vi_grounded_glossary_meaning"
    assert meta["spoken_sha256"] == hashlib.sha256(spoken.encode()).hexdigest()
    assert meta["core_answer_sha256"] == hashlib.sha256(answer.encode()).hexdigest()
    assert route._speech_proof(spoken, meta) == meta["spoken_sha256"]


def test_multiword_same_core_evidence_no_hardcoded_mapping():
    answer = (
        "**Cụm từ “fish and chips”**\n\n"
        "**Nghĩa tiếng Việt:** cá và khoai tây chiên\n"
        "**Phiên âm IPA:** chưa có nguồn đối chiếu\n\n"
        "**Nguồn:**\n1. Global Success — Lớp 4, tập 1, Unit 3 (trang PDF 75).\n"
        "2. Global Success — Lớp 9, tập 1, Unit 5 (trang PDF 99)."
    )
    _, spoken, _ = speech_projection(_result(answer), "fish and chips có nghĩa là gì?")
    assert spoken == "fish and chips."
    assert "Global Success" not in spoken


def test_reject_unverified_ocr_gloss_and_missing_evidence():
    answer = (
        '**Từ “employ”**\n'
        '**Nghĩa theo OCR Wordlist (chưa kiểm chứng):** thuê người\n'
        '**Nguồn:** trang PDF 150'
    )
    _, spoken, meta = speech_projection(_result(answer), "employ nghĩa là gì")
    assert spoken == "employ."
    assert meta["method"] == "vi_grounded_glossary_meaning"
    _, spoken_no_source, no_source_meta = speech_projection(
        _result(answer, evidence=[]), "employ nghĩa là gì"
    )
    assert spoken_no_source == ""
    assert no_source_meta["method"] == "vi_vocabulary_only_display"


def test_pronunciation_speech_does_not_guess_ipa_reading():
    answer = "**Từ “employ”**\n**Phiên âm IPA:** /ɪmˈplɔɪ/\n**Nguồn:** PDF 150"
    _, spoken, meta = speech_projection(
        _result(answer, "GET_WORD_PRONUNCIATION"), "employ phát âm sao"
    )
    assert spoken == "employ."
    assert "/ɪm" not in spoken
    assert meta["method"] == "vi_grounded_headword_only"


@pytest.mark.parametrize("state,step,label", [
    ({"phase": "waiting_wake", "running": True}, "wake", "Hello Mini"),
    ({"phase": "wake_ack", "running": True}, "wake_ack", "từ đánh thức"),
    ({"phase": "listening_command", "running": True}, "listening", "câu hỏi"),
    ({"phase": "thinking", "running": True}, "thinking", "câu trả lời"),
    ({"phase": "speaking", "running": True}, "speaking", "lời nói"),
    ({"phase": "waiting_robot", "running": True}, "waiting_robot", "kết nối"),
    ({"phase": "idle", "running": False, "last_tts_status": "completion_unconfirmed"},
     "tts_unconfirmed", "Chưa xác nhận"),
    ({"phase": "idle", "running": False, "last_tts_status": "sdk_ack_confirmed"},
     "tts_ack", "SDK"),
    ({"phase": "idle", "running": False, "last_error": "mic failed"},
     "error", "Chưa hoàn tất"),
])
def test_student_facing_state_projection(state, step, label):
    actual = s._assistant_ui_state(state)
    assert actual["step"] == step
    assert label in actual["label"]
    assert actual["hint"]
    assert actual["severity"] in {"listening", "ready", "warning", "busy", "error"}


def test_tts_stays_exact_with_split_text_and_sdk_ack_is_not_audibility():
    spoken = "Từ employ có nghĩa là tuyển dụng. Hãy xem câu trả lời trên màn hình nhé."
    parts = speech_chunks(spoken, limit=42)
    assert " ".join(parts) == spoken
    with patch.object(s, "speak_education_answer", return_value=True) as send, \
         patch.object(s, "_assistant_update"):
        outcome = route._perform_education_tts("robot", {"base_url": "http://fake"}, spoken)
    send.assert_called_once()
    assert send.call_args.args[1] == spoken
    assert outcome == {"tts_status": "sdk_ack_confirmed", "tts_error": None}


def test_tampered_spoken_text_fails_integrity_check():
    answer = "**Từ “book”**\n**Nghĩa tiếng Việt:** quyển sách\n**Nguồn:** PDF 1"
    _, spoken, meta = speech_projection(_result(answer), "book nghĩa là gì")
    with pytest.raises(HTTPException) as exc:
        route._speech_proof(spoken.replace("book", "bike"), meta)
    assert exc.value.status_code == 409


def test_web_ui_consumes_backend_ui_state_and_never_promises_audible_tts():
    js = (Path(__file__).resolve().parents[1] / "src/web/static/js/robot-chat.js").read_text(encoding="utf8")
    assert "a.ui_state||{}" in js
    assert "Robot đã nhận yêu cầu đọc" in js
    assert "Chưa xác nhận loa đã phát thành tiếng" in js
    assert "SDK đã xác nhận lệnh phát" not in js
