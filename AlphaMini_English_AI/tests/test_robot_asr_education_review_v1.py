"""Vietnamese education ASR: unknown transcripts must not become Core queries.

No physical recording, no robot SDK, no uploads.
"""
from threading import Event
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from pathlib import Path

from src.robot import service as s


def _diagnostics(probability=-0.18):
    return {"asr_diagnostics": {
        "capture_phase": "question", "status": "accepted",
        "mean_segment_logprob": probability,
    }, "review_transcript": False, "command_window_ms": 5000}


def test_ambiguous_vietnamese_phrases_require_review_without_guessing():
    samples = ["Lấy đứa phật, yôn.", "Chúng ta sẽ tìm tất cả bộ phim của chúng ta."]
    with patch.object(s, "_assistant_status", return_value=_diagnostics()):
        for phrase in samples:
            reason = s._assistant_asr_review_reason("mini", phrase)
            assert reason and "verify" in reason


def test_clear_educational_queries_are_not_blocked():
    phrases = [
        "Lấy từ vựng Unit 10 lớp 3",
        "Unit 6 lớp 2 dạy học về cái gì",
        "Từ book nghĩa là gì?",
        "Hãy đọc mẫu câu tiếng Anh",
        "What is a hobby?",
    ]
    with patch.object(s, "_assistant_status", return_value=_diagnostics()):
        for phrase in phrases:
            assert s._assistant_asr_review_reason("mini", phrase) == "", phrase


def test_low_decoder_log_probability_needs_review_even_for_educational_query():
    with patch.object(s, "_assistant_status", return_value=_diagnostics(-0.90)):
        assert "confidence low" in s._assistant_asr_review_reason(
            "mini", "Lấy từ vựng Unit 10 lớp 3"
        )


def test_only_recognized_practice_replies_bypass_lesson_target_check():
    reply = "Em thích chơi bóng đá với các bạn."
    with patch.object(s, "_assistant_status", return_value=_diagnostics()):
        assert s._assistant_asr_review_reason("mini", reply)
        assert not s._assistant_asr_review_reason("mini", reply, practice_active=True)
        assert s._assistant_asr_review_reason(
            "mini", "Cho em hỏi từ buốc công niên là gì ạ?", practice_active=True,
        )
    with patch.object(s, "_assistant_status", return_value=_diagnostics(-0.9)):
        assert s._assistant_asr_review_reason("mini", reply, practice_active=True)


def test_direct_misheard_phrase_never_queries_kb_and_preserves_exact_transcript():
    spoken = "Lấy đứa phật, yôn."
    updates = []
    session = SimpleNamespace(lock=MagicMock(), ask=MagicMock())
    # RLock not needed: _assistant_single_turn returns before obtaining session.
    with (
        patch.object(s, "_slot_for_robot", return_value={"base_url": "mock"}),
        patch.object(s, "_assistant_wait_for_question", return_value=spoken),
        patch.object(s, "_assistant_status", return_value=_diagnostics()),
        patch.object(s, "_assistant_update",
                     side_effect=lambda rid, **payload: updates.append(payload)),
        patch.object(s, "_education_session", return_value=session),
        patch.object(s, "speak_education_answer") as tts,
    ):
        s._assistant_single_turn("mini", Event())
    assert any(u.get("transcript_pending") == spoken
               and u.get("last_user_text") == spoken
               and u.get("asr_review_reason") for u in updates)
    session.ask.assert_not_called()
    tts.assert_not_called()


def test_wake_mode_misheard_vietnamese_is_not_sent_to_kb():
    spoken = "Chúng ta sẽ tìm tất cả bộ phim của chúng ta."
    updates = []
    qa = MagicMock()
    with (
        patch.object(s, "_slot_for_robot", return_value={"base_url": "mock", "port": 8770}),
        patch.object(s, "_assistant_command_asr", return_value="Hello Mini"),
        patch.object(s, "_assistant_play_wake_ack", return_value=True),
        patch.object(s, "_assistant_wait_for_question", return_value=spoken),
        patch.object(s, "_assistant_status", return_value=_diagnostics()),
        patch.object(s, "_assistant_update",
                     side_effect=lambda rid, **payload: updates.append(payload)),
        patch.object(s, "_education_session", return_value=qa),
        # Continuous voice remains active until explicit stop/review cancellation.
        # Simulate the learner stopping at the pending editable transcript.
        patch.object(s, "_assistant_wait_for_review_resolution", return_value=False),
    ):
        s._assistant_loop("mini", Event())
    assert any(u.get("transcript_pending") == spoken
               and u.get("asr_review_reason") for u in updates)
    qa.ask.assert_not_called()


def test_frontend_shows_reviewable_transcript_from_hello_mini_too():
    root = Path(__file__).resolve().parents[1]
    js = (root / "src/web/static/js/robot-chat.js").read_text(encoding="utf8")
    html = (root / "src/web/templates/robot_chat.html").read_text(encoding="utf8")
    assert "a.transcript_pending&&(reviewRequestedFor===rid||a.asr_review_reason)" in js
    assert 'reviewedTranscriptKey' in js
    assert 'id="reviewSpeech" type="checkbox"' in html
    assert 'robotPath("listen-once"),{language,review}' in js


def test_mixed_candidate_requires_native_review_even_with_high_confidence():
    diagnostics = _diagnostics(-0.15)
    diagnostics["asr_diagnostics"]["mixed_candidate"] = "acoustically_verified_gap"
    with patch.object(s, "_assistant_status", return_value=diagnostics):
        assert "mixed-language alternative" in s._assistant_asr_review_reason(
            "mini", "Từ boarding school nghĩa là gì?"
        )
