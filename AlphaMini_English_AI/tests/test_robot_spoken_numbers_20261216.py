"""Regression coverage for spoken numbers retained from Alpha Mini Whisper PCM text."""
from unittest.mock import patch

import pytest

from src.robot.spoken_numbers import normalize_education_numbers


@pytest.mark.parametrize(("heard", "expected"), [
    ("Lấy từ vựng Unit năm lớp ba", "Lấy từ vựng Unit 5 lớp 3"),
    ("Đọc Lesson hai trang hai mươi lăm", "Đọc Lesson 2 trang 25"),
    ("Lớp bốn Unit mười bài tập số hai", "Lớp 4 Unit 10 bài tập số 2"),
    ("Số một trăm hai mươi ba", "Số 123"),
    ("trang một trăm linh năm", "trang 105"),
    ("unit five lesson two page twenty", "unit 5 lesson 2 page 20"),
    ("Unit 5 lớp 3", "Unit 5 lớp 3"),
    ("Đọc 5 từ vựng trang ba", "Đọc 5 từ vựng trang 3"),
    ("Từ ba nghĩa là gì", "Từ ba nghĩa là gì"),
    ("Ba mẹ nói chuyện", "Ba mẹ nói chuyện"),
    ("Hôm nay là thứ hai", "Hôm nay là thứ hai"),
    ("học trong năm học này", "học trong năm học này"),
    ("lớp ba cho tôi bài tập", "lớp 3 cho tôi bài tập"),
    ("Lấy bài tập số bốn trang hai mươi", "Lấy bài tập số 4 trang 20"),
    ("Unit năm là gì", "Unit 5 là gì"),
    ("Bài học số không", "Bài học số 0"),
])
def test_number_normalization_only_where_explicit(heard, expected):
    normalized, evidence = normalize_education_numbers(heard)
    assert normalized == expected
    for item in evidence:
        assert item["heard"] and isinstance(item["value"], int)


def test_missing_number_cannot_be_invented():
    normalized, evidence = normalize_education_numbers("Cho tôi Unit lớp ba")
    assert normalized == "Cho tôi Unit lớp 3"
    assert all(item["slot"].lower() != "unit" for item in evidence)


def test_robot_web_service_normalizes_without_modifying_whisper_raw():
    from src.robot import service as s

    updates = []
    result = {
        "ok": True, "captured": True,
        "text": "Lấy từ vựng Unit năm lớp ba",
        "audio_bytes": 64000,
        "source_verified": True,
        "audio_source": "robot_mic_pcm",
        "source_robot_ip": "192.168.52.156",
        "voice_stats": {"speech_ms": 1800.0},
    }
    slot = {"base_url": "http://127.0.0.1:8770", "address": "192.168.52.156", "port": 8770}
    with patch.object(s, "ALPHA_MULTILINGUAL_ASR_ENABLED", True), \
            patch.object(s, "worker_request_at", return_value=result), \
            patch.object(s, "_assistant_update", side_effect=lambda *args, **kwargs: updates.append(kwargs)):
        text = s._assistant_command_asr(slot, 12000, robot_id="test-robot")
    assert text == "Lấy từ vựng Unit 5 lớp 3"
    assert result["text"] == "Lấy từ vựng Unit năm lớp ba"
    diagnostic = next(update["asr_diagnostics"] for update in updates if "asr_diagnostics" in update)
    assert diagnostic["raw_transcript"] == result["text"]
    assert [(entry["slot"].lower(), entry["value"]) for entry in diagnostic["number_conversions"]] == [
        ("unit", 5), ("lớp", 3),
    ]


def test_wake_phrase_stays_untouched():
    from src.robot import service as s
    result = {"ok": True, "captured": False, "text": "Hello Mini", "voice_stats": {}}
    with patch.object(s, "ALPHA_MULTILINGUAL_ASR_ENABLED", True), \
            patch.object(s, "worker_request_at", return_value=result):
        text = s._assistant_command_asr({"base_url": "http://127.0.0.1:8770"}, 3000, wake=True)
    assert text == "Hello Mini"


def test_missing_numeric_slot_requires_transcript_review():
    from src.robot.spoken_numbers import has_incomplete_number_reference as missing
    from src.robot import service as s
    assert missing("Cho tôi Unit lớp 3")
    assert missing("Đọc Lesson")
    assert not missing("Cho tôi Unit 5 lớp 3")
    assert not missing("Unit là gì?")
    with patch.object(s, "_assistant_status", return_value={"asr_diagnostics": {}}):
        assert "missing number" in s._assistant_asr_review_reason(
            "robot", "Cho tôi Unit lớp 3"
        )
