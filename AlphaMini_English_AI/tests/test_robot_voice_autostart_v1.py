"""Alpha Mini voice runtime activation regression; no physical microphone required."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import ipaddress
import threading

import pytest

from src.robot import service as s
from src.robot import voice_runtime as v


def test_voice_lan_route_uses_actual_robot_network_not_remembered_ip():
    fake = MagicMock()
    fake.__enter__.return_value = fake
    fake.getsockname.return_value = ("192.168.52.97", 54321)
    with patch.object(v.socket, "socket", return_value=fake):
        assert v.lan_ip_for_robot("192.168.52.220") == "192.168.52.97"
    fake.connect.assert_called_once_with(("192.168.52.220", 8800))


@pytest.mark.parametrize("address", ["127.0.0.1", "8.8.8.8", "169.254.2.3", "not-ip"])
def test_voice_refuses_non_private_robot_route(address):
    with pytest.raises(RuntimeError):
        v.lan_ip_for_robot(address)


def test_running_native_asr_reused_when_current_lan_matches():
    health = {"ok": True, "runtime": "alphamini-native", "model": "small",
              "offline": True, "lan_ip": "192.168.52.97"}
    with (patch.object(v, "lan_ip_for_robot", return_value="192.168.52.97"),
          patch.object(v, "_health", return_value=health),
          patch.object(v.subprocess, "Popen") as spawn):
        assert v.ensure_voice_asr("192.168.52.220") == health
    spawn.assert_not_called()


def test_stale_asr_lan_is_not_mistaken_for_ready():
    old = {"ok": True, "runtime": "alphamini-native", "model": "small",
           "offline": True, "lan_ip": "192.168.52.96"}
    with (patch.object(v, "lan_ip_for_robot", return_value="192.168.52.97"),
          patch.object(v, "_health", return_value=old),
          patch.object(v.subprocess, "Popen") as spawn):
        with pytest.raises(RuntimeError, match="LAN cũ"):
            v.ensure_voice_asr("192.168.52.220")
    spawn.assert_not_called()


def test_auto_worker_has_microphone_enabled_after_discovery():
    # Regression for the old worker subprocess environment where the SDK
    # was launched with ALPHA_MULTILINGUAL_ASR_ENABLED=false.
    from pathlib import Path
    code = (Path(__file__).resolve().parents[1]/"src/robot/service.py").read_text(encoding="utf-8")
    assert 'env["ALPHA_MULTILINGUAL_ASR_ENABLED"] = "true"' in code
    assert 'env.setdefault("ALPHA_MULTILINGUAL_ASR_ENABLED", "false")' not in code


def test_listen_button_uses_actual_connected_robot_to_boot_asr():
    with patch.dict(s.robots, {"robot-for-test": {
        "robot_id": "robot-for-test", "address": "192.168.52.220"
    }}, clear=False):
        thread = MagicMock()
        with (patch.object(s, "_slot_for_robot", return_value={"base_url": "http://worker"}),
              patch.object(s, "_assistant_threads", {}),
              patch.object(s.threading, "Thread", return_value=thread),
              patch.object(s, "_assistant_update"),
              patch.object(s, "_assistant_status", return_value={"running": True}),
              patch.object(s, "ALPHA_MULTILINGUAL_ASR_ENABLED", True),
              patch.object(v, "ensure_voice_asr", return_value={
                  "ok": True, "model": "small", "lan_ip": "192.168.52.97"}) as start):
            result = s._assistant_start_education("robot-for-test", direct=True)
        start.assert_called_once_with("192.168.52.220")
        thread.start.assert_called_once()
        assert result["running"] is True


def test_stopping_hello_mini_during_inflight_asr_does_not_report_timeout():
    event = threading.Event()
    updates = []
    def cancelled_asr(*args, **kwargs):
        event.set()
        raise TimeoutError("ASR cancelled by user")
    with (patch.object(s, "_slot_for_robot", return_value={"base_url": "http://worker", "port": 8770}),
          patch.object(s, "_assistant_command_asr", side_effect=cancelled_asr),
          patch.object(s, "_assistant_update", side_effect=lambda rid, **data: updates.append(data))):
        s._assistant_loop("robot-cancelled-voice-test", event)
    assert updates[-1]["phase"] == "idle"
    assert updates[-1]["running"] is False
    assert not any(item.get("phase") == "error" for item in updates)
    assert not any("timeout" in str(item.get("last_error") or "").lower() for item in updates)
