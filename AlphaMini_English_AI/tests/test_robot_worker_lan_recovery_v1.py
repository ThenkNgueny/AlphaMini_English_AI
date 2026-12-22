"""Regression tests: LAN SDK worker recovery and actionable manual-IP errors.

No physical robot, scanning or network access is required.
"""
from unittest.mock import MagicMock, patch
from pathlib import Path
import json

import pytest
from starlette.requests import Request

from src.robot import service as s
from src.web import routes_robot as api


def _request():
    return Request({
        "type": "http",
        "method": "POST",
        "scheme": "http",
        "path": "/api/robot/connect",
        "headers": [
            (b"host", b"127.0.0.1:8000"),
            (b"content-type", b"application/json"),
        ],
        "client": ("127.0.0.1", 52525),
        "server": ("127.0.0.1", 8000),
    })


def test_missing_primary_sdk_worker_autostarts_only_on_loopback(tmp_path):
    binary = tmp_path / ".runtime" / "robot" / ".venv" / "Scripts" / "python.exe"
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"dummy")  # Never execute: mocked Popen.
    slot = {"port": s.ALPHA_WORKER_PORT,
            "base_url": f"http://127.0.0.1:{s.ALPHA_WORKER_PORT}",
            "managed": False}
    proc = MagicMock()
    proc.poll.return_value = None
    with (patch.object(s, "APP_ROOT", tmp_path),
          patch.object(s, "_worker_status",
                       side_effect=[None, {"runtime": "alphamini-native"}]),
          patch.object(s.socket, "create_connection", side_effect=OSError("port free")),
          patch.object(s.subprocess, "Popen", return_value=proc) as popen):
        s._ensure_worker(slot)

    assert slot["managed"] is True
    assert slot["process"] is proc
    assert Path(slot["log_path"]).is_file()
    assert popen.call_args.kwargs["env"]["ALPHA_WORKER_HOST"] == "127.0.0.1"
    assert popen.call_args.kwargs["env"]["PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION"] == "python"


def test_never_spawn_worker_for_external_sdk_endpoint():
    slot = {"port": s.ALPHA_WORKER_PORT,
            "base_url": f"http://example.invalid:{s.ALPHA_WORKER_PORT}"}
    with (patch.object(s, "_worker_status", return_value=None),
          patch.object(s.subprocess, "Popen") as popen):
        with pytest.raises(RuntimeError, match="Worker"):
            s._ensure_worker(slot)
        popen.assert_not_called()


def test_discovery_unavailable_is_not_falsely_reported_success():
    with (patch.object(s, "_ensure_worker"),
          patch.object(s, "worker_request",
                       side_effect=ConnectionError("worker is offline"))):
        with pytest.raises(RuntimeError, match="Không thể quét LAN"):
            s.wifi_devices()


@pytest.mark.parametrize("cause,phrase", [
    ("TCP 192.168.52.220:8800 không phản hồi", "Không thể liên lạc"),
    ("Primary Alpha worker unavailable at http://127.0.0.1:8770", "dịch vụ điều khiển"),
    ("SDK connect returned without a live WebSocket", "chưa hoàn tất kết nối"),
])
def test_manual_ip_error_returns_reason_not_generic_sdk_failed(cause, phrase):
    with (patch.object(s, "AUTH_MODE", "local"),
          patch.object(s, "start_runtime"),
          patch.object(s, "connect_robot_by_ip",
                       return_value=(False, {"last_health_error": cause}))):
        response = api.connect(api.Connect(ip="192.168.52.220"), _request())
    assert response.status_code == 502
    payload = json.loads(response.body)
    assert payload["connected"] is False
    assert phrase.casefold() in payload["error"].casefold()
    assert payload["error"] != "SDK connect failed"
