"""On-demand offline Whisper Small launcher for the native Alpha Mini voice UI.

Chat can prepare the decoder before a voice action. The decoder listens on
loopback; its robot-audio ingest binds only to the Windows LAN IPv4 selected
by the route to the connected robot. No global firewall changes or downloads.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import os
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.error import URLError, HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
HOST = "127.0.0.1"
PORT = 8798
ASR_URL = f"http://{HOST}:{PORT}"
_lock = threading.RLock()
_log = logging.getLogger(__name__)


def lan_ip_for_robot(robot_ip: str) -> str:
    """Ask Windows routing for the real source IPv4 used to reach this robot."""
    try:
        robot = ipaddress.IPv4Address(str(robot_ip))
    except ipaddress.AddressValueError as exc:
        raise RuntimeError("Địa chỉ robot không phải IPv4 hợp lệ.") from exc
    if not robot.is_private or robot.is_loopback or robot.is_link_local or robot.is_unspecified:
        raise RuntimeError("Chỉ hỗ trợ robot trên mạng LAN riêng.")
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((str(robot), 8800))
            address = sock.getsockname()[0]
    except OSError as exc:
        raise RuntimeError("Không xác định được địa chỉ LAN của máy tính tới robot.") from exc
    ip = ipaddress.IPv4Address(address)
    if not ip.is_private or ip.is_loopback or ip.is_link_local:
        raise RuntimeError("Máy tính không có IP LAN hợp lệ để robot gửi âm thanh tới.")
    return str(ip)


PREVIEW_PORT = 8799
PREVIEW_MAX_BYTES = 15 * 32000 * 2

def _health(port: int = PORT) -> dict | None:
    try:
        with urlopen(f"http://{HOST}:{port}/health", timeout=2.5) as response:
            return json.loads(response.read() or b"{}")
    except (OSError, URLError, HTTPError, ValueError, TimeoutError):
        return None


def _port_in_use(port: int = PORT) -> bool:
    try:
        with socket.create_connection((HOST, port), timeout=0.35):
            return True
    except OSError:
        return False


def _validated_health(health: dict | None, lan_ip: str) -> bool:
    if not health or health.get("runtime") != "alphamini-native":
        return False
    if health.get("model") != "small" or health.get("offline") is not True:
        return False
    advertised = str(health.get("lan_ip") or "")
    if advertised != lan_ip:
        raise RuntimeError(
            f"Whisper đang dùng địa chỉ LAN cũ {advertised or '(trống)'}; "
            f"máy hiện dùng {lan_ip}. Hãy khởi động lại dịch vụ ASR cũ."
        )
    return bool(health.get("ok"))


def ensure_voice_asr(robot_ip: str, *, timeout: float = 90.0) -> dict:
    """Start or reuse one verified native local ASR service; no robot actions."""
    return _ensure_asr(lan_ip_for_robot(robot_ip), PORT, timeout)


def _ensure_asr(lan_ip: str, port: int, timeout: float) -> dict:
    with _lock:
        health = _health(port)
        if _validated_health(health, lan_ip):
            return health
        if _port_in_use(port):
            raise RuntimeError(f"Cổng {port} đang được dịch vụ khác sử dụng.")

        exe = ROOT / ".runtime" / "robot" / ".asr-venv" / "Scripts" / "python.exe"
        script = ROOT / "src" / "robot" / "multilingual_asr_service.py"
        if not exe.is_file() or not script.is_file():
            raise RuntimeError("Thiếu môi trường Whisper Small tại .runtime/robot/.asr-venv.")
        profile = ROOT / "config" / "robot" / "asr_runtime.json"
        if not profile.is_file():
            raise RuntimeError("Thiếu cấu hình Whisper Small đã kiểm định.")

        env = os.environ.copy()
        env.update({
            "ALPHA_ASR_HOST": HOST,
            "ALPHA_ASR_PORT": str(port),
            "ALPHA_ASR_PREVIEW_ONLY": "1" if port == PREVIEW_PORT else "0",
            "ALPHA_ASR_LAN_IP": lan_ip,
            "ALPHA_MULTILINGUAL_ASR_ENABLED": "true",
            "PYTHONDONTWRITEBYTECODE": "1",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
        })
        log_dir = ROOT / ".runtime" / "robot" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"{port}-on-demand.log"
        with log_path.open("ab") as output:
            proc = subprocess.Popen(
                [str(exe), str(script)],
                cwd=str(ROOT), env=env,
                stdout=output, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        _log.info("Starting local Whisper Small PID=%s LAN=%s", proc.pid, lan_ip)
        deadline = time.monotonic() + max(3.0, timeout)
        while time.monotonic() < deadline:
            health = _health(port)
            if _validated_health(health, lan_ip):
                return health
            if proc.poll() is not None:
                try:
                    detail = log_path.read_text(encoding="utf-8", errors="replace")[-500:].strip()
                except OSError:
                    detail = ""
                raise RuntimeError(
                    "Whisper Small không khởi động thành công. "
                    + (detail or f"Xem nhật ký {log_path}.")
                )
            time.sleep(0.4)
        raise RuntimeError(f"Whisper Small quá thời gian khởi động. Kiểm tra {log_path}.")


def ensure_preview_asr() -> dict:
    health = _ensure_asr("", PREVIEW_PORT, 45)
    if health.get("preview_only") is not True:
        raise RuntimeError("Whisper cho micro máy tính chưa sẵn sàng.")
    return health


def transcribe_browser_pcm(data: bytes, hotwords: str = "", *, english_word_only: bool = False) -> dict:
    """Use the separate loopback-only preview worker, never robot ingest."""
    if not 6400 <= len(data) <= PREVIEW_MAX_BYTES or len(data) % 2:
        raise ValueError("invalid PCM length")
    if english_word_only and (len(data) > 6 * 32000 * 2 or hotwords):
        raise ValueError("English word preview must be short and unprompted")
    health = ensure_preview_asr()
    if english_word_only and health.get("english_word_preview") is not True:
        raise RuntimeError("Whisper preview service not available")
    req = Request(f"http://{HOST}:{PREVIEW_PORT}/preview-transcript", data=data,
                  headers={"Content-Type": "application/x-alphamini-pcm",
                           "X-AlphaMini-Hotwords": hotwords,
                           "X-AlphaMini-Preview-Mode": "english-word" if english_word_only else "sentence"}, method="POST")
    with urlopen(req, timeout=30) as response:
        return json.loads(response.read(32768) or b"{}")
