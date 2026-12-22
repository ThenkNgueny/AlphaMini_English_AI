"""Read-only P5 hardware preflight never claims to certify physical audio."""
from unittest.mock import patch

import pytest

from scripts import robot_hardware_preflight as preflight


def test_preflight_without_connected_robot_is_pending():
    def fake(path):
        if path.endswith("/auth/session"):
            return {"required": False, "authenticated": True}
        if path.endswith("/health"):
            return {"overall": "standby", "components": [
                {"id": "worker", "state": "ready"},
                {"id": "asr", "state": "standby"}
            ]}
        if path.endswith("/robots"):
            return {"robots": []}
        raise AssertionError(path)

    with patch.object(preflight, "local_get", side_effect=fake):
        result = preflight.preflight()
    assert result["status"] == "NO_SELECTED_CONNECTED_ROBOT"
    assert result["physical_audio_certified"] is False


def test_connected_worker_is_not_vietnamese_tts_quality_certificate():
    def fake(path):
        if path.endswith("/auth/session"):
            return {"required": False}
        if path.endswith("/health"):
            return {"overall": "ready", "components": [
                {"id": "worker", "state": "ready"},
                {"id": "asr", "state": "ready"}
            ]}
        if path.endswith("/robots"):
            return {"robots": [{
                "robot_id": "r1", "connected": True, "address": "192.168.1.4"
            }]}
        if "/education/state?" in path:
            return {"assistant": {
                "ui_state": {"step": "idle"},
                "last_tts_status": "sdk_ack_confirmed",
                "asr_diagnostics": {
                    "source_verified": True, "audio_source": "robot_mic_pcm",
                    "source_robot_ip": "192.168.1.4",
                },
            }}
        raise AssertionError(path)

    with patch.object(preflight, "local_get", side_effect=fake):
        result = preflight.preflight("r1")
    assert result["status"] == "ROBOT_CONNECTED_RUNTIME_READY"
    assert result["checks"]["last_sdk_tts_ack"]
    assert result["checks"]["last_robot_pcm_source_verified"]
    assert result["physical_audio_certified"] is False


def test_pin_mode_does_not_bypass_authentication():
    with patch.object(preflight, "local_get", return_value={
        "required": True, "authenticated": False
    }):
        result = preflight.preflight()
    assert result["status"] == "PIN_REQUIRED"
    assert result["physical_audio_certified"] is False


def test_preflight_refuses_external_urls_and_post_endpoints():
    with pytest.raises(ValueError):
        preflight.local_get("https://example.com/")
    with pytest.raises(ValueError):
        preflight.local_get("/api/robot/command")
