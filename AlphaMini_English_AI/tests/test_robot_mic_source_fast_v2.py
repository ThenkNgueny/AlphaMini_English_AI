"""Alpha Mini robot-microphone provenance, fast wake, and UI timing regressions.

Mocks are used: no microphone, movement or QA is triggered by these tests.
"""
from pathlib import Path
from unittest.mock import patch
import pytest

from src.robot import service as s
from src.web.routes_robot import VoiceOptions


def _transcription(**overrides):
    payload = {
        "ok": True,
        "captured": True,
        "text": "What does book mean?",
        "audio_bytes": 190400,
        "audio_source": "robot_mic_pcm",
        "source_robot_ip": "192.168.52.220",
        "source_verified": True,
        "language": "en",
        "voice_stats": {"speech_ms": 1650},
    }
    payload.update(overrides)
    return payload


def test_robot_mic_pcm_verified_and_visible_to_status():
    updates = []
    slot = {"base_url": "http://127.0.0.1:8770", "address": "192.168.52.220"}
    with (patch.object(s, "ALPHA_MULTILINGUAL_ASR_ENABLED", True),
          patch.object(s, "_assistant_status", return_value={"asr_language": "en"}),
          patch.object(s, "_assistant_update", side_effect=lambda rid, **v: updates.append(v)),
          patch.object(s, "worker_request_at", return_value=_transcription()) as worker):
        text = s._assistant_command_asr(slot, 3000, robot_id="test-robot", wake=False)
    assert text == "What does book mean?"
    assert worker.call_args.kwargs["payload"]["time_limit_ms"] == 3000
    assert worker.call_args.kwargs["payload"]["wake_only"] is False
    diagnostics = [x["asr_diagnostics"] for x in updates if "asr_diagnostics" in x][-1]
    assert diagnostics["source_verified"] is True
    assert diagnostics["audio_source"] == "robot_mic_pcm"
    assert diagnostics["source_robot_ip"] == "192.168.52.220"


@pytest.mark.parametrize("invalid", [
    {"audio_source": "pc_microphone"},
    {"source_robot_ip": "192.168.52.157"},
    {"source_verified": False},
    {"source_robot_ip": ""},
])
def test_other_microphones_or_wrong_robot_cannot_answer_as_our_robot(invalid):
    slot = {"base_url": "http://127.0.0.1:8770", "address": "192.168.52.220"}
    with (patch.object(s, "ALPHA_MULTILINGUAL_ASR_ENABLED", True),
          patch.object(s, "_assistant_status", return_value={"asr_language": "vi"}),
          patch.object(s, "_assistant_update"),
          patch.object(s, "worker_request_at", return_value=_transcription(**invalid))):
        with pytest.raises(RuntimeError, match="micro Alpha Mini"):
            s._assistant_command_asr(slot, 3000, robot_id="test-robot")


def test_wake_uses_short_fixed_phrase_decoder_and_robot_mic():
    slot = {"base_url": "http://127.0.0.1:8770", "address": "192.168.52.220"}
    with (patch.object(s, "ALPHA_MULTILINGUAL_ASR_ENABLED", True),
          patch.object(s, "_assistant_update"),
          patch.object(s, "worker_request_at", return_value=_transcription(text="Hello Mini")) as worker):
        assert s._assistant_command_asr(slot, 3000, wake=True) == "Hello Mini"
    payload = worker.call_args.kwargs["payload"]
    assert payload["wake_only"] is True
    assert payload["language"] == "en"
    assert payload["time_limit_ms"] == 3000


def test_voice_presets_keep_robot_mic_and_browser_preview_separate():
    assert VoiceOptions().listen_seconds == 12
    assert VoiceOptions(listen_seconds=5).listen_seconds == 5
    assert VoiceOptions().language == 'auto'
    root = Path(__file__).resolve().parents[1]
    html = (root / "src/web/templates/robot_chat.html").read_text(encoding="utf-8")
    js = (root / "src/web/static/js/robot-chat.js").read_text(encoding="utf-8")
    # The 3s limit is an internal SDK clip size, not a human-facing deadline.
    assert 'id="listenSeconds"' not in html
    assert "micro tích hợp Alpha Mini qua LAN, không dùng micro máy tính" in html
    assert "d.source_verified&&d.audio_source" in js
    assert 'listenSeconds' not in js
    browser = (root / 'src/web/static/js/robot-chat-voice-ui.js').read_text(encoding='utf-8')
    assert '/api/robot/education/browser-transcript' in browser
    assert '/api/robot/education/chat' not in browser


def test_wake_requires_full_robot_name_not_generic_hello():
    assert s._assistant_extract_after_wake("Hello.", "hello mini") is None
    assert s._assistant_extract_after_wake("I said hello", "hello mini") is None
    assert s._assistant_extract_after_wake("Hello Mini!", "hello mini") == ""
    assert s._assistant_extract_after_wake("Hey Mini", "hello mini") is None
