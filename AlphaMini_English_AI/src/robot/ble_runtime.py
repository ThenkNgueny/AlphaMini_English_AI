"""On-demand BLE Bridge for explicit user Bluetooth scan, not app startup.

Only 127.0.0.1:8766 is allowed. Existing project-owned healthy services are
reused; occupied foreign ports refuse. No scan, SDK connect, or microphone
capture is performed here.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import threading
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
PORT = 8766
HOST = "127.0.0.1"
HEALTH_URL = f"http://{HOST}:{PORT}/api/health"
_lock = threading.RLock()
_owned_process = None


def _health():
    try:
        with urlopen(HEALTH_URL, timeout=1.5) as response:
            result = json.load(response)
        if (result.get("ok") is True and
                result.get("service") == "windows-ble-shared" and
                result.get("backend") == "bleak-windows"):
            return result
    except (OSError, ValueError, TypeError, TimeoutError):
        pass
    return None


def _occupied():
    try:
        with socket.create_connection((HOST, PORT), timeout=0.3):
            return True
    except OSError:
        return False


def ensure_ble_bridge(*, timeout: float = 18.0) -> dict:
    """Start only after the operator explicitly presses Quét Bluetooth."""
    global _owned_process
    with _lock:
        ready = _health()
        if ready is not None:
            return ready
        if _occupied():
            raise RuntimeError(
                "Cổng Bluetooth 8766 đang do dịch vụ khác hoặc bản cũ sử dụng. "
                "Không tự ghi đè tiến trình này."
            )
        python = ROOT / ".runtime" / "robot" / ".venv" / "Scripts" / "python.exe"
        script = ROOT / "src" / "robot" / "workers" / "ble_bridge_windows.py"
        if not python.is_file() or not script.is_file():
            raise RuntimeError(
                "Thiếu môi trường Alpha Mini SDK/BLE trong .runtime/robot/.venv."
            )
        logs = ROOT / ".runtime" / "robot" / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        logfile = logs / "8766-on-demand.log"
        env = os.environ.copy()
        env.update({
            "ALPHA_MINI_BLE_HOST": HOST,
            "ALPHA_MINI_BLE_PORT": str(PORT),
            "PYTHONPATH": str(ROOT / "src" / "robot" / "vendor"),
            "PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION": "python",
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        with logfile.open("ab") as output:
            proc = subprocess.Popen(
                [str(python), str(script)], cwd=str(ROOT / ".runtime" / "robot"),
                env=env, stdout=output, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        _owned_process = proc
        deadline = time.monotonic() + max(2.0, min(timeout, 60.0))
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(
                    "BLE Bridge dừng khi khởi động. Xem nhật ký " + str(logfile)
                )
            ready = _health()
            if ready is not None:
                return ready
            time.sleep(0.2)
        # Do not leave our own failed startup as an orphan. Never touch
        # a pre-existing process or a different port owner.
        if proc.poll() is None:
            proc.terminate()
        raise RuntimeError(
            "BLE Bridge chưa sẵn sàng; xem nhật ký " + str(logfile)
        )
