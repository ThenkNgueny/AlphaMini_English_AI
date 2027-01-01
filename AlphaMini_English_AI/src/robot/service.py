from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import unicodedata
from difflib import SequenceMatcher
import secrets
import sys
import socket
import ipaddress
import concurrent.futures
import subprocess
import queue
import random
import threading
import time
import uuid
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

# Alpha Mini SDK uses old generated protobuf files.
# Keep compatibility with modern protobuf runtime before importing SDK.


from .system_health import collect_health
from . import education_client as education

# AlphaMini SDK 0.1.x expects the pre-v11 ``websockets`` client API
# (notably ``ClientConnection.closed``).  Newer websockets releases removed
# that property, so adapt the SDK's WebSocket client at the bridge boundary
# instead of modifying site-packages or forcing a global package downgrade.


HOST = os.getenv("ALPHA_MINI_HOST", "0.0.0.0")
PORT = int(os.getenv("ALPHA_MINI_PORT", "8000"))
DISCOVERY_TIMEOUT = float(os.getenv("ALPHA_MINI_DISCOVERY_TIMEOUT", "5"))
LAN_PROBE_TIMEOUT = float(os.getenv("ALPHA_MINI_LAN_PROBE_TIMEOUT", "0.15"))
LAN_PROBE_WORKERS = max(1, int(os.getenv("ALPHA_MINI_LAN_PROBE_WORKERS", "64")))
LAN_PROBE_MAX_HOSTS = max(16, int(os.getenv("ALPHA_MINI_LAN_PROBE_MAX_HOSTS", "512")))
LAN_PROBE_PORTS = tuple(int(p) for p in os.getenv("ALPHA_MINI_LAN_PROBE_PORTS", "80,443").split(",") if p.strip())
WINDOWS_NET_TIMEOUT = float(os.getenv("ALPHA_MINI_WINDOWS_NET_TIMEOUT", "3"))
BLE_BRIDGE_URL = os.getenv("ALPHA_MINI_BLE_BRIDGE_URL", "http://127.0.0.1:8766").rstrip("/")
BLE_BRIDGE_PORT = int(os.getenv("ALPHA_MINI_BLE_PORT", "8766"))
BLE_BRIDGE_TIMEOUT = float(os.getenv("ALPHA_MINI_BLE_BRIDGE_TIMEOUT", "10"))
ALPHA_WORKER_URL = os.getenv("ALPHA_MINI_WORKER_URL", "http://127.0.0.1:8770").rstrip("/")
ALPHA_WORKER_PORT = int(os.getenv("ALPHA_MINI_WORKER_PORT", "8770"))
ALPHA_WORKER_TIMEOUT = float(os.getenv("ALPHA_MINI_WORKER_TIMEOUT", "45"))
ALPHA_WORKER_CONNECT_TIMEOUT = float(os.getenv("ALPHA_MINI_WORKER_CONNECT_TIMEOUT", "90"))
ALPHA_WORKER_POOL_SIZE = max(1, int(os.getenv("ALPHA_MINI_WORKER_POOL_SIZE", "16")))
ALPHA_WORKER_PREWARM_COUNT = max(1, min(int(os.getenv("ALPHA_MINI_WORKER_PREWARM_COUNT", "4")), ALPHA_WORKER_POOL_SIZE))
ALPHA_WORKER_POOL_START_PORT = int(os.getenv("ALPHA_MINI_WORKER_POOL_START_PORT", str(ALPHA_WORKER_PORT)))
ALPHA_WORKER_SPAWN_TIMEOUT = max(2.0, float(os.getenv("ALPHA_MINI_WORKER_SPAWN_TIMEOUT", "8")))
ALPHA_SYNC_LEAD_MS = max(10.0, min(float(os.getenv("ALPHA_MINI_SYNC_LEAD_MS", "35")), 1000.0))
ALPHA_MINI_COMMAND_ASR_HINTS = os.getenv(
    "ALPHA_MINI_COMMAND_ASR_HINTS",
    "Đồng Nai, Đồng Nai City, Biên Hòa, DNTU, AIBOT DNTU, Đại học Công nghệ Đồng Nai, Dong Nai Technology University, Việt Nam, Vietnam, Long Khánh, Trảng Bom",
).strip()[:800]
ALPHA_ASR_EDUCATION_CONTEXT = (
    "Từ vựng, học từ vựng, phát âm, nghĩa của từ, Unit, lớp, "
    "bài học, sách tiếng Anh, ngữ pháp, mẫu câu, bài đọc."
)
ALPHA_MULTILINGUAL_ASR_ENABLED = os.getenv("ALPHA_MULTILINGUAL_ASR_ENABLED", "true").lower() == "true"
APP_ROOT = Path(__file__).resolve().parents[2]
ROBOT_RUNTIME = APP_ROOT / ".runtime" / "robot" / "runtime"
# Local single-user mode by default; optional PIN mode is explicit.
AUTH_MODE = os.getenv("ALPHAMINI_ROBOT_AUTH_MODE", "local").strip().lower()
if AUTH_MODE not in {"local", "pin"}:
    raise RuntimeError("ALPHAMINI_ROBOT_AUTH_MODE must be local or pin")
CONTROL_PIN = ""

AUTH_COOKIE_NAME = "alpha_mini_session"
AUTH_SESSION_TTL = max(900, int(os.getenv("ALPHA_MINI_AUTH_SESSION_TTL", str(12 * 3600))))
AUTH_MAX_FAILURES = max(3, int(os.getenv("ALPHA_MINI_AUTH_MAX_FAILURES", "5")))
AUTH_BLOCK_SECONDS = max(30, int(os.getenv("ALPHA_MINI_AUTH_BLOCK_SECONDS", "60")))
QUEUE_STATE_PATH = ROBOT_RUNTIME / "fleet_action_queue.json"
KNOWN_ROBOTS_PATH = ROBOT_RUNTIME / "known_robots.json"
_known_robots_lock = threading.Lock()
WORKERS_DIR = Path(__file__).resolve().parent / "workers"
BROADCAST_EXECUTOR = concurrent.futures.ThreadPoolExecutor(
    max_workers=ALPHA_WORKER_POOL_SIZE,
    thread_name_prefix="alpha-broadcast",
)


# Listening-test MP3 samples (one sample examination track for each grade).
# This is NOT the complete Global Success textbook audio catalog.
LISTENING_DIR = ROBOT_RUNTIME / "listening_audio" / "global_success"
LISTENING_TRACKS = {
    "grade1": {"grade": 1, "filename": "lop_1_de_on_hk2_01.mp3", "duration_seconds": 247},
    "grade2": {"grade": 2, "filename": "lop_2_de_on_hk2_15.mp3", "duration_seconds": 209},
    "grade3": {"grade": 3, "filename": "lop_3_de_on_hk2_25.mp3", "duration_seconds": 446},
    "grade4": {"grade": 4, "filename": "lop_4_de_on_hk2_07.mp3", "duration_seconds": 277},
    "grade5": {"grade": 5, "filename": "lop_5_de_on_hk2_05.mp3", "duration_seconds": 517},
}
_listening_lock = threading.RLock()
_listening_media_tokens: dict[str, dict[str, Any]] = {}
_listening_sessions: dict[str, dict[str, Any]] = {}


def _listening_catalog() -> list[dict[str, Any]]:
    items = []
    for track_id, entry in LISTENING_TRACKS.items():
        path = LISTENING_DIR / entry["filename"]
        if path.is_file():
            items.append({
                "track_id": track_id, "grade": entry["grade"], "name": "Đề ôn tập HK2 – Lớp " + str(entry["grade"]),
                "filename": entry["filename"], "duration_seconds": entry["duration_seconds"],
                "size_bytes": path.stat().st_size,
                "preview_url": "/api/listening/preview/" + track_id,
            })
    return items


def worker_request(path: str, method: str = "GET", payload: dict[str, Any] | None = None, timeout: float | None = None) -> dict[str, Any]:
    """Call Windows AlphaMini SDK worker (real WiFi network side)."""
    base_url = ALPHA_WORKER_URL
    if not base_url:
        base_url = f"http://127.0.0.1:{ALPHA_WORKER_PORT}"
    url = base_url.rstrip("/") + path
    body = json.dumps(payload or {}).encode("utf-8") if method != "GET" else None
    request = Request(url, data=body, method=method, headers={"Content-Type": "application/json"})
    request_timeout = ALPHA_WORKER_TIMEOUT if timeout is None else max(1.0, float(timeout))
    with urlopen(request, timeout=request_timeout) as response:
        return json.loads(response.read() or b"{}")


def worker_request_at(base_url: str, path: str, method: str = "GET", payload: dict[str, Any] | None = None,
                      timeout: float | None = None) -> dict[str, Any]:
    """Call one specific Alpha Mini worker from the multi-robot pool."""
    url = base_url.rstrip("/") + path
    body = json.dumps(payload or {}).encode("utf-8") if method != "GET" else None
    request = Request(url, data=body, method=method, headers={"Content-Type": "application/json"})
    request_timeout = ALPHA_WORKER_TIMEOUT if timeout is None else max(1.0, float(timeout))
    with urlopen(request, timeout=request_timeout) as response:
        return json.loads(response.read() or b"{}")


def worker_ble_request(path: str, method: str = "GET", payload: dict[str, Any] | None = None,
                       timeout: float | None = None) -> dict[str, Any]:
    """Call Windows BLE bridge running on port 8766.

    Provisioning contains several robot-side stages (fresh BLE resolve, handshake,
    Wi-Fi scan, association and status verification), so callers may opt into a
    longer timeout instead of being cut off by the short discovery default.
    """
    url = windows_host_url() + path
    body = json.dumps(payload or {}).encode("utf-8") if method != "GET" else None
    request = Request(url, data=body, method=method, headers={"Content-Type": "application/json"})
    request_timeout = BLE_BRIDGE_TIMEOUT if timeout is None else max(1.0, float(timeout))
    with urlopen(request, timeout=request_timeout) as response:
        return json.loads(response.read() or b"{}")


def combined_lan_ble_discovery() -> dict[str, Any]:
    """Merge Windows LAN inventory with BLE advertisements into one device list."""
    lan_error = None
    ble_error = None
    try:
        health = worker_request("/api/lan/health-check", timeout=ALPHA_WORKER_CONNECT_TIMEOUT)
        lan_devices = []
        for item in health.get("results", []) or []:
            if not item.get("alpha_mini"):
                continue
            port = int(item.get("port", 8800) or 8800)
            methods = list(item.get("discovery_method") or ["lan"])
            lan_devices.append({
                "name": str(item.get("name") or "Alpha Mini"),
                "ip": str(item.get("ip", "")),
                "port": port,
                "mac": str(item.get("mac") or ""),
                "hostname": str(item.get("server") or ""),
                "reachable": bool(item.get("lan_reachable", True)),
                "sdk_ready": bool(item.get("tcp_reachable")),
                "verified": bool(item.get("verified")),
                "stale": bool(item.get("stale", False)),
                "age_seconds": item.get("age_seconds"),
                "discovery_method": methods,
                "open_ports": list(item.get("open_ports") or ([port] if item.get("tcp_reachable") else [])),
                "alpha_mini": True,
                "model": "Alpha Mini",
            })
        lan = dict(health)
        lan["devices"] = lan_devices
        lan["devices_found"] = len(lan_devices)
    except Exception as exc:
        lan_error = str(exc)
        lan = {"ok": False, "devices": [], "error": lan_error}
    try:
        ble = worker_ble_request("/api/scan", "POST", {})
    except Exception as exc:
        ble_error = str(exc)
        ble = {"devices": [], "error": ble_error}
    ble_devices = ble.get("devices", []) or []
    lan_devices = lan.get("devices", []) or []

    alpha_ble = [d for d in ble_devices if d.get("alpha_mini_candidate")]
    alpha_ble_by_address = {str(d.get("address", "")).lower(): d for d in alpha_ble if d.get("address")}
    alpha_ble_by_name = {}
    for device in alpha_ble:
        key = str(device.get("name") or "").strip().lower()
        if key:
            alpha_ble_by_name.setdefault(key, []).append(device)
    merged = []
    for item in lan_devices:
        row = dict(item)
        is_alpha = bool(row.get("alpha_mini"))
        ble_match = None
        # Exact BLE address can match a LAN MAC when the OS exposes the same
        # identity. If Windows randomizes the BLE address, fall back to the
        # configured Alpha Mini LAN IP and the known EDU advertisement.
        mac = str(row.get("mac", "")).lower()
        if mac and mac in alpha_ble_by_address:
            ble_match = alpha_ble_by_address[mac]
        if not ble_match:
            name_key = str(row.get("name") or "").strip().lower()
            name_matches = alpha_ble_by_name.get(name_key, []) if name_key else []
            if len(name_matches) == 1:
                ble_match = name_matches[0]
        # Never attach one BLE advertisement to multiple LAN robots. BLE and
        # Wi-Fi interfaces may expose different addresses, so only correlate
        # automatically when the identity is exact or the pairing is uniquely
        # one-to-one. Otherwise keep BLE as a separate discovery record.
        if is_alpha and not ble_match and len(lan_devices) == 1 and len(alpha_ble) == 1:
            ble_match = alpha_ble[0]
        if ble_match:
            is_alpha = True
            row["model"] = "Alpha Mini"
            row["ble"] = {
                "name": ble_match.get("name"),
                "address": ble_match.get("address"),
                "rssi": ble_match.get("rssi"),
                "service_uuids": ble_match.get("service_uuids", []),
                "alpha_mini_candidate": True,
            }
            row["discovery_method"] = list(dict.fromkeys((row.get("discovery_method") or []) + ["ble"]))
        row["alpha_mini"] = is_alpha
        if is_alpha:
            row["model"] = "Alpha Mini"
        merged.append(row)

    # BLE-only Alpha Mini advertisements remain visible even when LAN is not
    # reachable yet, which is useful during robot Wi-Fi provisioning.
    for d in alpha_ble:
        if not any(x.get("ble", {}).get("address") == d.get("address") for x in merged):
            merged.append({
                "ip": "",
                "mac": "",
                "hostname": "",
                "reachable": False,
                "discovery_method": ["ble"],
                "open_ports": [],
                "alpha_mini": True,
                "model": "Alpha Mini",
                "ble": {
                    "name": d.get("name"),
                    "address": d.get("address"),
                    "rssi": d.get("rssi"),
                    "service_uuids": d.get("service_uuids", []),
                    "alpha_mini_candidate": True,
                },
            })

    merged.sort(key=lambda x: (not x.get("alpha_mini", False), x.get("ip", "")))
    return {
        "ok": bool(lan.get("ok", False) or alpha_ble),
        "subnet": lan.get("subnet"),
        "interface": lan.get("interface"),
        "hosts_scanned": lan.get("hosts_scanned", 0),
        "devices_found": len(merged),
        "devices": merged,
        "lan": lan,
        "ble": {"devices_found": len(ble_devices), "alpha_mini_found": len(alpha_ble), "devices": ble_devices, "error": ble_error},
        "note": "LAN inventory được hợp nhất với BLE advertisement; Alpha Mini được chuẩn hóa model='Alpha Mini' và vẫn hiển thị khi chỉ BLE phát hiện được.",
    }


def windows_host_url() -> str:
    """Return the local native-Windows BLE service endpoint."""
    return BLE_BRIDGE_URL or f"http://127.0.0.1:{BLE_BRIDGE_PORT}"

logging.basicConfig(level=os.getenv("ALPHA_MINI_LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("alpha-mini-bridge")

_state_lock = threading.RLock()
connected = False
selected: dict[str, Any] | None = None
last_error: str | None = None
last_activity = 0.0
_connection_lock = threading.Lock()
CONNECT_RETRIES = max(1, int(os.getenv("ALPHA_MINI_CONNECT_RETRIES", "3")))
CONNECT_RETRY_DELAY = float(os.getenv("ALPHA_MINI_CONNECT_RETRY_DELAY", "2"))
HEARTBEAT_INTERVAL = float(os.getenv("ALPHA_MINI_HEARTBEAT_INTERVAL", "5"))
AUTO_RECONNECT = os.getenv("ALPHA_MINI_AUTO_RECONNECT", "false").lower() == "true"
RECONNECT_BASE_DELAY = max(1.0, float(os.getenv("ALPHA_MINI_RECONNECT_BASE_DELAY", "2")))
RECONNECT_MAX_DELAY = max(RECONNECT_BASE_DELAY, float(os.getenv("ALPHA_MINI_RECONNECT_MAX_DELAY", "30")))
FLEET_REFRESH_INTERVAL = max(2.0, float(os.getenv("ALPHA_MINI_FLEET_REFRESH_INTERVAL", "5")))
FLEET_LOST_GRACE = max(FLEET_REFRESH_INTERVAL, float(os.getenv("ALPHA_MINI_FLEET_LOST_GRACE", "10")))
_last_device: dict[str, Any] | None = None
robots: dict[str, dict[str, Any]] = {}
_reconnect_lock = threading.RLock()
_reconnect_inflight: set[str] = set()
_connect_address_locks_guard = threading.RLock()
_connect_address_locks: dict[str, threading.RLock] = {}


def _connect_lock_for_address(address: str) -> threading.RLock:
    key = str(address or "").strip().lower()
    with _connect_address_locks_guard:
        lock = _connect_address_locks.get(key)
        if lock is None:
            lock = threading.RLock()
            _connect_address_locks[key] = lock
        return lock

_auth_lock = threading.RLock()
_auth_sessions: dict[str, float] = {}
_auth_failures: dict[str, dict[str, Any]] = {}
_event_condition = threading.Condition()
_event_version = 0
_event_last: dict[str, Any] = {"type": "bootstrap", "at": time.time()}

def _auth_required() -> bool:
    return AUTH_MODE == "pin"

def _auth_cleanup(now: float | None = None) -> None:
    now = time.time() if now is None else now
    with _auth_lock:
        expired = [token for token, expiry in _auth_sessions.items() if expiry <= now]
        for token in expired:
            _auth_sessions.pop(token, None)
        stale_ips = [ip for ip, row in _auth_failures.items() if float(row.get("blocked_until", 0) or 0) <= now and now - float(row.get("last_at", 0) or 0) > 600]
        for ip in stale_ips:
            _auth_failures.pop(ip, None)

def _auth_validate(token: str) -> bool:
    if not _auth_required():
        return True
    if not token:
        return False
    now = time.time()
    _auth_cleanup(now)
    with _auth_lock:
        expiry = float(_auth_sessions.get(token, 0) or 0)
        if expiry <= now:
            _auth_sessions.pop(token, None)
            return False
        return True

def _auth_login(pin: str, client_ip: str) -> tuple[bool, str | None, int, str | None]:
    if not _auth_required():
        return True, None, AUTH_SESSION_TTL, None
    now = time.time()
    with _auth_lock:
        row = _auth_failures.setdefault(client_ip, {"count": 0, "blocked_until": 0.0, "last_at": 0.0})
        blocked_until = float(row.get("blocked_until", 0) or 0)
        if blocked_until > now:
            return False, None, int(max(1, blocked_until - now)), "Quá nhiều lần nhập sai PIN. Hãy thử lại sau."
        if not secrets.compare_digest(str(pin or ""), CONTROL_PIN):
            row["count"] = int(row.get("count", 0) or 0) + 1
            row["last_at"] = now
            if row["count"] >= AUTH_MAX_FAILURES:
                row["blocked_until"] = now + AUTH_BLOCK_SECONDS
                row["count"] = 0
                return False, None, AUTH_BLOCK_SECONDS, "Sai PIN quá nhiều lần. Tạm khóa đăng nhập."
            return False, None, 0, "PIN không đúng."
        _auth_failures.pop(client_ip, None)
        token = secrets.token_urlsafe(32)
        _auth_sessions[token] = now + AUTH_SESSION_TTL
        return True, token, AUTH_SESSION_TTL, None

def _auth_logout(token: str) -> None:
    if not token:
        return
    with _auth_lock:
        _auth_sessions.pop(token, None)

def _publish_event(kind: str, data: dict[str, Any] | None = None) -> int:
    global _event_version, _event_last
    with _event_condition:
        _event_version += 1
        _event_last = {"type": str(kind), "at": time.time(), **(data or {})}
        _event_condition.notify_all()
        return _event_version

# AI assistant configuration is global for the local console while each robot has
# its own wake/listen loop. The API key is never returned to the browser. On
# Windows it is persisted with DPAPI bound to the current Windows user.
ASSISTANT_CONFIG_PATH = ROBOT_RUNTIME / "assistant.json"
# Core is the only QA/LLM provider. Keep only speech-recognition settings.
ASSISTANT_DEFAULTS = {
    "wake_word": "hello mini",
    "wake_ack_audio": "wakeup_2",
    "wake_ack_fallback_audio": "wakeup_1",
    "wake_ack_settle_ms": 1200,
    "wake_mode": "strict_phrase",
    "auto_listen": False,
    "wake_window_ms": 3000,
    "command_window_ms": 12000,  # 3s clips truncate Vietnamese education questions.
    "asr_language": "auto",
    "asr_lesson_mode": "general",
    "asr_vocabulary": "",
}
_assistant_config_lock = threading.RLock()
_assistant_config: dict[str, Any] = dict(ASSISTANT_DEFAULTS)
_assistant_sessions_lock = threading.RLock()
_assistant_sessions: dict[str, dict[str, Any]] = {}
_assistant_threads: dict[str, threading.Thread] = {}
_assistant_stop_events: dict[str, threading.Event] = {}
ASSISTANT_FOLLOW_UP_SECONDS = 8









def _load_assistant_config() -> None:
    """Load only ASR settings, never external LLM credentials."""
    try:
        if not ASSISTANT_CONFIG_PATH.is_file():
            return
        saved = json.loads(ASSISTANT_CONFIG_PATH.read_text(encoding="utf-8"))
        if not isinstance(saved, dict):
            return
        for key, allowed in (("asr_language", {"auto", "vi", "en"}),
                             ("asr_lesson_mode", {"general", "alphabet", "vocabulary"})):
            value = str(saved.get(key, "")).lower()
            if value in allowed:
                _assistant_config[key] = value
        for key in ("wake_window_ms", "command_window_ms"):
            value = saved.get(key)
            if type(value) is int and 2500 <= value <= 30000:
                _assistant_config[key] = value
        if isinstance(saved.get("asr_vocabulary"), str):
            value = " ".join(saved["asr_vocabulary"].split())
            if len(value) <= 240:
                _assistant_config["asr_vocabulary"] = value
    except (OSError, ValueError, TypeError):
        log.warning("Could not load speech settings; using defaults.")




# Repair display strings that were UTF-8 bytes accidentally decoded as Windows-1252.
# Keep this table ASCII-only via Unicode escapes so the repair code itself cannot be
# corrupted by an editor/code-page round trip.  Signatures are multi-character on
# purpose: valid Vietnamese such as "ĐÃ" or "Âm" must never be treated as mojibake.
_MOJIBAKE_SIGNATURES = (
    "\u00c3\u00a0", "\u00c3\u00a1", "\u00c3\u00a2", "\u00c3\u00a3", "\u00c3\u00a8", "\u00c3\u00a9", "\u00c3\u00aa",
    "\u00c3\u00ac", "\u00c3\u00ad", "\u00c3\u00b2", "\u00c3\u00b3", "\u00c3\u00b4", "\u00c3\u00b5", "\u00c3\u00b9", "\u00c3\u00ba", "\u00c3\u00bd",
    "\u00c4\u2018", "\u00c4\u0090", "\u00e1\u00ba", "\u00e1\u00bb", "\u00e2\u20ac", "\u00e2\u2020", "\u00e2\u0153", "\u00e2\u00ad",
    "\u00f0\u0178", "\u00c6\u00b0", "\u00c6\u00a1", "\u00c2\u00b7", "\u00c2\u00a0",
)
_CP1252_REVERSE = {}
for _b in range(256):
    try:
        _CP1252_REVERSE[bytes([_b]).decode("cp1252")] = _b
    except UnicodeDecodeError:
        pass


def _display_mojibake_score(value: str) -> int:
    return sum(value.count(sig) for sig in _MOJIBAKE_SIGNATURES) + sum(1 for ch in value if 0x80 <= ord(ch) <= 0x9F)


def _display_char_byte(ch: str):
    code = ord(ch)
    if code <= 0xFF:
        return code
    return _CP1252_REVERSE.get(ch)


def _repair_display_run(value: str) -> str:
    current = value
    if not current or _display_mojibake_score(current) == 0:
        return current
    for _ in range(3):
        raw = bytearray()
        for ch in current:
            byte = _display_char_byte(ch)
            if byte is None:
                return current
            raw.append(byte)
        try:
            candidate = bytes(raw).decode("utf-8")
        except UnicodeDecodeError:
            return current
        if _display_mojibake_score(candidate) >= _display_mojibake_score(current):
            break
        current = candidate
    return current


def _repair_display_text(value: str) -> str:
    # Repair only byte-representable runs. This also fixes mixed strings where a
    # correct Vietnamese character surrounds a broken cp1252-decoded segment.
    source = str(value)
    if not source or _display_mojibake_score(source) == 0:
        return source
    out, run = [], []
    def flush():
        if run:
            out.append(_repair_display_run("".join(run)))
            run.clear()
    for ch in source:
        if _display_char_byte(ch) is None:
            flush()
            out.append(ch)
        else:
            run.append(ch)
    flush()
    return "".join(out)


def _clean_display_payload(value):
    if isinstance(value, str):
        return _repair_display_text(value)
    if isinstance(value, dict):
        return {key: _clean_display_payload(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_clean_display_payload(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_clean_display_payload(item) for item in value)
    return value








_load_assistant_config()

# One authoritative fleet-level FIFO for robot actions. Individual workers still
# own the SDK session for their robot, but they no longer define the global
# sequence. The bridge dispatches one shared item to every target, waits for the
# whole group to finish, then advances to the next item.
FLEET_ACTION_QUEUE_MAX = max(8, int(os.getenv("ALPHA_MINI_FLEET_ACTION_QUEUE_MAX", "128")))
FLEET_ACTION_TIMEOUT = max(5.0, float(os.getenv("ALPHA_MINI_FLEET_ACTION_TIMEOUT", "120")))
FLEET_ACTION_POLL_INTERVAL = max(0.05, float(os.getenv("ALPHA_MINI_FLEET_ACTION_POLL_INTERVAL", "0.15")))
_fleet_action_queue: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=FLEET_ACTION_QUEUE_MAX)
_fleet_action_lock = threading.RLock()
_fleet_action_generation = 0
_fleet_action_sequence = 0
_fleet_action_current: dict[str, Any] | None = None
_fleet_action_history: list[dict[str, Any]] = []
_fleet_action_paused = False
_fleet_action_pause_condition = threading.Condition(_fleet_action_lock)
_fleet_action_persist_lock = threading.Lock()

_worker_pool_lock = threading.RLock()
_worker_slots: dict[int, dict[str, Any]] = {
    ALPHA_WORKER_PORT: {
        "port": ALPHA_WORKER_PORT,
        "base_url": ALPHA_WORKER_URL or f"http://127.0.0.1:{ALPHA_WORKER_PORT}",
        "process": None,
        "managed": False,
        "robot_id": None,
        "address": None,
        "reserved": False,
    }
}
for _prewarm_port in range(ALPHA_WORKER_POOL_START_PORT, ALPHA_WORKER_POOL_START_PORT + ALPHA_WORKER_PREWARM_COUNT):
    if _prewarm_port in _worker_slots:
        continue
    _worker_slots[_prewarm_port] = {
        "port": _prewarm_port,
        "base_url": f"http://127.0.0.1:{_prewarm_port}",
        "process": None,
        "managed": True,
        "robot_id": None,
        "address": None,
        "reserved": False,
    }


def _worker_ports() -> list[int]:
    ports = [ALPHA_WORKER_PORT]
    for port in range(ALPHA_WORKER_POOL_START_PORT, ALPHA_WORKER_POOL_START_PORT + ALPHA_WORKER_POOL_SIZE):
        if port not in ports:
            ports.append(port)
    return ports[:ALPHA_WORKER_POOL_SIZE]


def _slot_for_port(port: int) -> dict[str, Any]:
    slot = _worker_slots.get(port)
    if slot is None:
        slot = {
            "port": port,
            "base_url": f"http://127.0.0.1:{port}",
            "process": None,
            "managed": port != ALPHA_WORKER_PORT,
            "robot_id": None,
            "address": None,
            "reserved": False,
        }
        _worker_slots[port] = slot
    return slot


def _worker_status(slot: dict[str, Any], timeout: float = 2.0) -> dict[str, Any] | None:
    started = time.perf_counter()
    try:
        result = worker_request_at(slot["base_url"], "/api/status", timeout=timeout)
        if result.get("runtime")!="alphamini-native":
            raise RuntimeError("Cổng SDK đang được AlphaMini Web cũ sử dụng. Hãy dừng bản cũ và chạy start_robot.ps1.")
        slot["last_latency_ms"] = round((time.perf_counter() - started) * 1000.0, 1)
        slot["last_health_at"] = time.time()
        slot["consecutive_failures"] = 0
        return result
    except Exception as exc:
        slot["last_latency_ms"] = None
        slot["last_health_at"] = time.time()
        slot["consecutive_failures"] = int(slot.get("consecutive_failures", 0) or 0) + 1
        slot["last_health_error"] = str(exc)
        return None


def _ensure_worker(slot: dict[str, Any]) -> None:
    if _worker_status(slot, timeout=0.8) is not None:
        return
    port = int(slot["port"])
    if port == ALPHA_WORKER_PORT:
        # An explicit LAN scan or manual connect should recover a missing
        # local primary SDK worker without requiring ASR/audio bootstrapping.
        # A non-local/custom worker endpoint remains externally managed.
        endpoint = urlparse(str(slot["base_url"]))
        if (endpoint.scheme != "http"
                or endpoint.hostname not in ("127.0.0.1", "localhost")
                or (endpoint.port or 80) != port):
            raise RuntimeError(
                f"Alpha Mini SDK Worker {slot['base_url']} chưa chạy. "
                "Hãy khởi động dịch vụ Worker đã cấu hình."
            )
    # The Worker may be listening but not yet responding, or another program
    # may own this port. In either case NEVER spawn a second SDK service.
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
            raise RuntimeError(
                f"Cổng SDK {port} đã có tiến trình nhưng chưa xác minh được "
                "AlphaMini Worker. Không khởi chạy trùng hoặc dừng tiến trình khác."
            )
    except (ConnectionRefusedError, TimeoutError, OSError):
        pass
    script = WORKERS_DIR / "windows_alpha_worker.py"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(__file__).resolve().parent / "vendor")
    env["PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION"] = "python"
    env["ALPHA_WORKER_PORT"] = str(port)
    env["ALPHA_WORKER_HOST"] = "127.0.0.1"
    env["ALPHA_AUTO_CONNECT"] = "false"
    env["ALPHA_AUTO_RECONNECT"] = "false"
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    # Preserve startup and SDK errors on disk instead of discarding stderr:
    # this is essential when TCP 8800 is reachable but the handshake fails.
    python_exe = APP_ROOT / ".runtime" / "robot" / ".venv" / "Scripts" / "python.exe"
    if not python_exe.is_file():
        raise RuntimeError("Thiếu Python SDK cho Alpha Mini tại .runtime/robot/.venv.")
    log_dir = APP_ROOT / ".runtime" / "robot" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / f"{port}-auto.log"
    # The worker may be launched by LAN discovery before the operator opens
    # Voice Chat. Keep its microphone API enabled for later explicit requests.
    env["ALPHA_MULTILINGUAL_ASR_ENABLED"] = "true"
    with log_file.open("ab") as stream:
        process = subprocess.Popen(
            [str(python_exe), str(script)], cwd=str(WORKERS_DIR), env=env,
            stdout=stream, stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
    slot["log_path"] = str(log_file)
    slot["process"] = process
    slot["managed"] = True
    deadline = time.time() + ALPHA_WORKER_SPAWN_TIMEOUT
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                f"Windows SDK Worker {port} dừng khi khởi động. "
                f"Kiểm tra nhật ký: {slot.get('log_path', '')}"
            )
        if _worker_status(slot, timeout=0.8) is not None:
            log.info("Alpha worker pool started port=%s", port)
            return
        time.sleep(0.15)
    raise TimeoutError(
        f"Windows SDK Worker {port} không phản hồi sau khi khởi động. "
        f"Kiểm tra nhật ký: {slot.get('log_path', '')}"
    )


def prepare_sdk_worker() -> dict[str, Any]:
    """Warm the local Windows worker, not a robot-side control session."""
    with _worker_pool_lock:
        slot = _slot_for_port(ALPHA_WORKER_PORT)
        _ensure_worker(slot)
        status = _worker_status(slot, timeout=1.2)
        if status is None or status.get("runtime") != "alphamini-native":
            raise RuntimeError("SDK Worker trên Windows chưa phản hồi. Bấm Thử lại.")
    return {"ok": True, "worker_ready": True,
            "connected": status.get("connected") is True, "robot_sdk_port": 8800}


def probe_known_robot_sdk(address: str) -> dict[str, Any]:
    """Bounded TCP readiness retry for a previously identified LAN robot only.

    Does not open a control session, change firmware, persist discovery, or set
    desired_connected. A TCP response is not equivalent to an SDK handshake.
    """
    try:
        ip = ipaddress.IPv4Address(address)
    except ValueError as exc:
        raise ValueError("IP phải là IPv4 hợp lệ") from exc
    if not ip.is_private or ip.is_loopback or ip.is_unspecified or ip.is_link_local:
        raise ValueError("Chỉ kiểm tra robot qua IPv4 LAN riêng")
    host = str(ip)
    with _state_lock:
        known = any(row.get("alpha_mini") is True
                    and str(row.get("address") or row.get("ip") or "") == host
                    for row in robots.values())
    if not known:
        raise ValueError("Chưa xác định robot này. Hãy quét LAN để kiểm tra lại.")
    prepare_sdk_worker()
    # A verified, already-open session is the only path that reports connected.
    with _worker_pool_lock:
        slots = [slot for slot in _worker_slots.values() if slot.get("address") == host]
        connected = False
        for slot in slots:
            state = _worker_status(slot, timeout=1.2) or {}
            device = state.get("device") or {}
            if (state.get("runtime") == "alphamini-native" and state.get("connected") is True
                    and str(device.get("address") or device.get("ip") or "") == host):
                connected = True
                break
    sdk_ready = connected
    if not sdk_ready:
        # Wi-Fi activation and SDK startup are independent. Give the real
        # robot a short grace period, never send a guessed BLE command.
        for attempt in range(3):
            try:
                with socket.create_connection((host, 8800), timeout=0.6):
                    sdk_ready = True
                    break
            except OSError:
                if attempt < 2:
                    time.sleep(0.4)
    if connected:
        message = "Robot đã kết nối SDK."
    elif sdk_ready:
        message = "Cổng SDK của robot đã phản hồi. Bấm Kết nối SDK để bắt đầu."
    else:
        message = ("SDK trên Windows đã sẵn sàng nhưng robot chưa phản hồi cổng 8800. "
                   "Kiểm tra robot đã bật chế độ SDK/EDU, cùng mạng Wi-Fi, không bị mạng cô lập; rồi bấm Kiểm tra lại.")
    return {"ok": True, "worker_ready": True, "sdk_ready": sdk_ready,
            "connected": connected, "ip": host, "port": 8800, "message": message}


def _allocate_worker(robot_id: str, address: str) -> dict[str, Any]:
    """Reserve one independent SDK worker for one robot."""
    with _worker_pool_lock:
        for slot in _worker_slots.values():
            if slot.get("robot_id") == robot_id or (address and slot.get("address") == address):
                _ensure_worker(slot)
                slot["reserved"] = True
                return slot
        for port in _worker_ports():
            slot = _slot_for_port(port)
            if slot.get("reserved"):
                continue
            _ensure_worker(slot)
            status = _worker_status(slot, timeout=1.5) or {}
            current = status.get("device") or {}
            current_address = str(current.get("address") or "")
            if status.get("connected"):
                slot["address"] = current_address or slot.get("address")
                if current_address == address:
                    slot["robot_id"] = robot_id
                    slot["reserved"] = True
                    return slot
                continue
            slot["robot_id"] = robot_id
            slot["address"] = address
            slot["reserved"] = True
            return slot
    raise RuntimeError(f"Worker pool is full ({ALPHA_WORKER_POOL_SIZE} Alpha Mini robots max)")


def _release_slot_reservation(slot: dict[str, Any], *, keep_assignment: bool) -> None:
    with _worker_pool_lock:
        slot["reserved"] = False
        if not keep_assignment:
            slot["robot_id"] = None
            slot["address"] = None


def _connected_slots() -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    duplicate_slots: list[tuple[dict[str, Any], str, int]] = []
    seen_by_address: dict[str, dict[str, Any]] = {}
    with _worker_pool_lock:
        slots = sorted(_worker_slots.values(), key=lambda item: int(item.get("port") or 0))
    for slot in slots:
        status = _worker_status(slot, timeout=1.0)
        if not status or not status.get("connected"):
            continue
        device = status.get("device") or {}
        address = str(device.get("address") or slot.get("address") or "").strip()
        if address:
            slot["address"] = address
            winner = seen_by_address.get(address)
            if winner is not None:
                duplicate_slots.append((slot, address, int(winner.get("port") or 0)))
                continue
            seen_by_address[address] = slot
        result.append({**slot, "status": status})

    # Defensive cleanup: even if old state/races created two SDK sessions for the
    # same robot, keep one and release the duplicate immediately.
    for slot, address, winner_port in duplicate_slots:
        try:
            worker_request_at(slot["base_url"], "/api/release", method="POST", payload={}, timeout=6)
        except Exception as exc:
            log.warning("Duplicate worker release failed port=%s address=%s: %s", slot.get("port"), address, exc)
        with _worker_pool_lock:
            slot["robot_id"] = None
            slot["address"] = None
            slot["reserved"] = False
        log.warning(
            "Released duplicate SDK session address=%s duplicate_port=%s winner_port=%s",
            address, slot.get("port"), winner_port,
        )
    return result


def _sync_robot_connection_flags() -> None:
    connected_by_address: dict[str, dict[str, Any]] = {}
    for slot in _connected_slots():
        address = str(slot.get("address") or "")
        if address:
            connected_by_address[address] = slot
    with _state_lock:
        known_addresses = {
            str(robot.get("address") or robot.get("ip") or ""): rid
            for rid, robot in robots.items()
            if robot.get("address") or robot.get("ip")
        }
        # Adopt worker sessions that came up before the bridge inventory, notably
        # the primary worker's automatic reconnect after a full app restart.
        for address, slot in connected_by_address.items():
            if address in known_addresses:
                continue
            status = slot.get("status") or {}
            device = status.get("device") or {}
            rid = _robot_id("Alpha Mini", address, 8800)
            robots[rid] = {
                "robot_id": rid,
                "name": str(device.get("name") or "Alpha Mini"),
                "address": address,
                "ip": address,
                "port": 8800,
                "alpha_mini": True,
                "model": "Alpha Mini",
                "discovery": "worker_session",
                "discovery_method": ["worker_session"],
                "connected": True,
                "status": "connected",
                "worker_port": slot["port"],
            }
            slot["robot_id"] = rid
        with _fleet_action_lock:
            busy_targets = set((_fleet_action_current or {}).get("robot_ids") or [])
        now_health = time.time()
        for rid, robot in robots.items():
            slot = connected_by_address.get(str(robot.get("address") or robot.get("ip") or ""))
            was_connected = bool(robot.get("connected"))
            previous_health = str(robot.get("health_state") or "")
            robot["connected"] = bool(slot)
            robot["last_health_at"] = now_health
            if slot:
                robot["online"] = True
                robot["last_seen_at"] = now_health
                robot.pop("missing_since", None)
                robot["status"] = "connected"
                robot["health_state"] = "BUSY" if rid in busy_targets else "READY"
                robot["latency_ms"] = slot.get("last_latency_ms")
                robot["consecutive_failures"] = int(slot.get("consecutive_failures", 0) or 0)
                if previous_health in {"RECONNECTING", "DEGRADED", "OFFLINE"}:
                    robot["last_recovered_at"] = now_health
            elif was_connected:
                robot["online"] = False
                robot["missing_since"] = float(robot.get("missing_since", 0) or now_health)
                robot["status"] = "lost"
                wants_reconnect = bool(robot.get("desired_connected", False)) and AUTO_RECONNECT
                robot["health_state"] = "RECONNECTING" if wants_reconnect else "OFFLINE"
                robot["reconnect_count"] = int(robot.get("reconnect_count", 0) or 0) + 1
                robot["consecutive_failures"] = int(robot.get("consecutive_failures", 0) or 0) + 1
                if wants_reconnect:
                    robot["reconnect_attempts"] = 0
                    robot["next_reconnect_at"] = now_health + RECONNECT_BASE_DELAY
            elif robot.get("online") is False or robot.get("status") == "lost":
                robot["status"] = "lost"
                robot["health_state"] = "RECONNECTING" if robot.get("desired_connected") and AUTO_RECONNECT else "OFFLINE"
            else:
                robot["status"] = "discovered" if robot.get("status") != "error" else "error"
                robot["health_state"] = "DEGRADED" if robot.get("status") == "error" else "DISCOVERED"
            if slot:
                robot["worker_port"] = slot["port"]
                slot["robot_id"] = rid
            else:
                robot.pop("worker_port", None)


def run(coro):
    return asyncio.run(coro)


def set_state(*, is_connected: bool | None = None, device: dict[str, Any] | None = None, error: str | None = None) -> None:
    global connected, selected, last_error, last_activity
    with _state_lock:
        if is_connected is not None:
            connected = is_connected
        if device is not None:
            selected = device
        if is_connected is False:
            selected = None
        last_error = error
        last_activity = time.time()


def get_state() -> dict[str, Any]:
    with _state_lock:
        return {"connected": connected, "device": selected, "last_error": last_error, "last_activity": last_activity}


def _local_subnet() -> tuple[str, int] | None:
    """Return the active native-Windows IPv4 subnet."""
    command = [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        "Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } | Sort-Object @{Expression={ if ($_.InterfaceAlias -eq 'Wi-Fi') { 0 } else { 1 } }} | Select-Object -First 1 IPAddress,PrefixLength | ConvertTo-Json -Compress",
    ]
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=WINDOWS_NET_TIMEOUT, check=False)
        if completed.returncode != 0 or not completed.stdout.strip():
            return None
        value = json.loads(completed.stdout)
        network = ipaddress.ip_network(f"{value['IPAddress']}/{int(value['PrefixLength'])}", strict=False)
        return str(network.network_address), network.prefixlen
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


def windows_network_diagnostic() -> dict[str, Any]:
    """Read Windows-side network information without assuming a specific Wi-Fi subnet."""
    commands = {
        "ipconfig": ["powershell.exe", "-NoProfile", "-Command", "Get-NetIPConfiguration | Select-Object InterfaceAlias,IPv4Address,IPv4DefaultGateway,NetProfile | ConvertTo-Json -Depth 4"],
        "arp": ["powershell.exe", "-NoProfile", "-Command", "arp.exe -a"],
        "wifi": ["powershell.exe", "-NoProfile", "-Command", "Get-NetConnectionProfile | Select-Object Name,InterfaceAlias,NetworkCategory,IPv4Connectivity,IPv6Connectivity | ConvertTo-Json -Depth 4"],
    }
    result: dict[str, Any] = {"available": False, "ipconfig": None, "arp": None, "wifi": None, "error": None}
    for key, command in commands.items():
        try:
            completed = subprocess.run(command, capture_output=True, text=True,
                                       timeout=WINDOWS_NET_TIMEOUT, check=False)
            if completed.returncode == 0:
                result[key] = completed.stdout.strip()
                result["available"] = True
            elif completed.stderr.strip():
                result["error"] = completed.stderr.strip()
        except (OSError, subprocess.SubprocessError) as exc:
            result["error"] = str(exc)
    return result


def lan_diagnostics() -> dict[str, Any]:
    """Combine SDK discovery context with WSL and Windows network diagnostics."""
    local = _local_subnet()
    windows = windows_network_diagnostic()
    sdk_result: list[dict[str, Any]] = []
    sdk_error = None
    try:
        sdk_result = wifi_devices()
    except Exception as exc:
        sdk_error = str(exc)
    return {
        "sdk_devices": sdk_result,
        "sdk_error": sdk_error,
        "sdk_robot_type": "MINI",
        "wsl_subnet": f"{local[0]}/{local[1]}" if local else None,
        "wsl_nat_likely": bool(local and windows.get("available")),
        "windows_wifi_hint": "Xem IPv4Address/InterfaceAlias trong windows.ipconfig để xác định Wi-Fi thật.",
        "windows": windows,
        "windows_network_available": bool(windows.get("available")),
        "windows_network_error": windows.get("error"),
        "windows_arp_present": bool(windows.get("arp")),
        "windows_wifi_present": bool(windows.get("wifi")),
        "next_step": "Kiểm tra Alpha Mini và Windows có cùng SSID/LAN. Nếu Windows có IPv4 192.168.x.x hoặc 10.x.x.x khác subnet WSL, WSL NAT có thể không nhận được mDNS; discovery native cần chạy trên Windows hoặc WSL mirrored networking.",
        "network_mode_hint": "Nếu subnet WSL khác IPv4 Wi-Fi Windows, WSL có thể đang NAT; native SDK mDNS discovery nên chạy trên Windows hoặc dùng WSL mirrored networking.",
        "wifi_profile": windows.get("wifi"),
        "recommended_architecture": "Windows BLE/Wi-Fi SDK worker + WSL web bridge; WSL chỉ điều phối HTTP khi mDNS không đi qua NAT.",
        "discovery_status": "SDK discovery is authoritative; Windows network data is diagnostic only.",
    }


def _probe_host_port(host: str, port: int) -> dict[str, Any] | None:
    try:
        with socket.create_connection((host, port), timeout=LAN_PROBE_TIMEOUT):
            return {"address": host, "port": port, "open": True}
    except OSError:
        return None


def subnet_probe() -> dict[str, Any]:
    subnet_info = _local_subnet()
    if not subnet_info:
        return {"ok": False, "error": "Không xác định được IPv4 subnet của WSL", "hosts_scanned": 0, "open_ports": []}
    network_text, prefix = subnet_info
    network = ipaddress.ip_network(f"{network_text}/{prefix}", strict=False)
    hosts = list(network.hosts())
    truncated = len(hosts) > LAN_PROBE_MAX_HOSTS
    hosts = hosts[:LAN_PROBE_MAX_HOSTS]
    jobs = [(str(host), port) for host in hosts for port in LAN_PROBE_PORTS]
    open_ports: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=LAN_PROBE_WORKERS) as pool:
        for result in pool.map(lambda job: _probe_host_port(*job), jobs):
            if result:
                open_ports.append(result)
    return {"ok": True, "subnet": f"{network.network_address}/{network.prefixlen}",
            "hosts_scanned": len(hosts), "truncated": truncated,
            "ports_tested": list(LAN_PROBE_PORTS), "open_ports": open_ports,
            "note": "TCP port open chỉ cho biết endpoint phản hồi TCP; không khẳng định đó là Alpha Mini.",
        }


def _robot_id(name: str, address: str, port: int) -> str:
    # Firmware can report truncated/changing names ("A", "Alp", "Alpha Mini").
    # Using the name in identity creates duplicate logical robots for one IP,
    # which can make two SDK workers fight over the same physical WebSocket.
    canonical_address = str(address or "").strip().lower()
    canonical_port = int(port or 8800)
    identity = f"{canonical_address}|{canonical_port}"
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"alpha-mini:{identity}"))


def wifi_devices(*, fresh_only: bool = False) -> list[dict[str, Any]]:
    """Discover and normalize Alpha Mini devices returned by the Windows LAN worker."""
    try:
        # Scan is an explicit user action: ensure the real Windows SDK worker
        # exists instead of silently returning only remembered offline robots.
        with _worker_pool_lock:
            _ensure_worker(_slot_for_port(ALPHA_WORKER_PORT))
        worker_devices = worker_request("/api/discover").get("devices", [])
        devices = []
        for raw in worker_devices:
            address = str(raw.get("address") or raw.get("ip") or "").strip()
            if not address:
                continue
            try:
                port = int(raw.get("port") or 8800)
            except (TypeError, ValueError):
                port = 8800
            if port <= 0:
                port = 8800
            methods = raw.get("discovery_method") or raw.get("discovery") or []
            if isinstance(methods, str):
                methods = [methods]
            stale = bool(raw.get("stale", False))
            sdk_ready = bool(raw.get("sdk_ready", raw.get("tcp_reachable", False)))
            reachable = bool(raw.get("reachable", raw.get("lan_reachable", True)))
            online = bool(sdk_ready or (reachable and not stale))
            devices.append({
                **raw,
                "name": str(raw.get("name") or "Alpha Mini"),
                "address": address,
                "ip": address,
                "port": port,
                "alpha_mini": True,
                "model": "Alpha Mini",
                "discovery": "windows_worker",
                "discovery_method": list(dict.fromkeys([*methods, "windows_worker"])),
                "reachable": reachable,
                "sdk_ready": sdk_ready,
                "stale": stale,
                "online": online,
            })
        log.info("Windows worker discovery returned %s devices", len(devices))
    except Exception as exc:
        log.warning("Windows worker discovery unavailable: %s", exc)
        # Never present remembered offline records as a successful fresh scan.
        raise RuntimeError(
            "Không thể quét LAN vì dịch vụ SDK Worker chưa sẵn sàng. "
            + str(exc)[:260]
        ) from exc

    now_wall = time.time()
    with _state_lock:
        discovered_ids = set()
        for device in devices:
            device_name = str(device.get("name") or "").strip()
            robot_id = next(
                (rid for rid, existing in robots.items()
                 if str(existing.get("address") or existing.get("ip") or "") == device["address"]),
                None,
            )
            # DHCP recovery: a named EDU unit may return with a new IPv4 address.
            # Preserve its existing robot_id/intent by matching the durable robot
            # name before creating a brand-new fleet identity.
            if robot_id is None and device_name and device_name.lower() != "alpha mini":
                robot_id = next(
                    (rid for rid, existing in robots.items()
                     if existing.get("desired_connected")
                     and str(existing.get("name") or "").strip() == device_name),
                    None,
                )
            robot_id = robot_id or _robot_id(device["name"], device["address"], device["port"])
            previous = robots.get(robot_id, {})
            previous_address = str(previous.get("address") or previous.get("ip") or "").strip()
            if not device.get("online", False) and device.get("stale", False) and not previous:
                continue
            discovered_ids.add(robot_id)
            connected_now = bool(previous.get("connected", False))
            online_now = bool(device.get("online", False) or connected_now)
            last_seen_at = now_wall if online_now else float(previous.get("last_seen_at", 0) or 0)
            missing_since = None if online_now else float(previous.get("missing_since", 0) or now_wall)
            robots[robot_id] = {
                **device,
                "robot_id": robot_id,
                "status": "connected" if connected_now else ("discovered" if online_now else "lost"),
                "connected": connected_now,
                "online": online_now,
                # Discovery alone never claims a worker. Explicit Connect or a
                # remembered session sets this to True and owns reconnect.
                "desired_connected": bool(previous.get("desired_connected", connected_now)),
                "last_seen_at": last_seen_at,
            }
            if missing_since is not None:
                robots[robot_id]["missing_since"] = missing_since
                # Never evict a remembered target that the operator explicitly
                # wants connected. It must stay in the fleet long enough for the
                # reconnect scheduler to recover it after app/PC/network restarts.
                if (not connected_now and not robots[robot_id].get("desired_connected")
                        and now_wall - missing_since >= FLEET_LOST_GRACE):
                    robots.pop(robot_id, None)
                    continue
            else:
                robots[robot_id].pop("missing_since", None)
            if previous_address and previous_address != device["address"] and robots[robot_id].get("desired_connected"):
                log.info("Alpha Mini DHCP remap name=%s old=%s new=%s", device_name, previous_address, device["address"])
                _remember_robot(robots[robot_id], desired_connected=True)
                robots[robot_id]["next_reconnect_at"] = 0.0
                robots[robot_id]["health_state"] = "RECONNECTING" if not connected_now else "READY"

        # A transient discovery miss should not make the UI flicker. Mark the
        # robot lost first, then remove it after a short grace period. This also
        # clears obsolete DHCP addresses when the same unit returns elsewhere.
        for rid, robot in list(robots.items()):
            if robot.get("discovery") != "windows_worker" or robot.get("connected") or rid in discovered_ids:
                continue
            robot["online"] = False
            robot["status"] = "lost"
            robot["missing_since"] = float(robot.get("missing_since", 0) or now_wall)
            if (not robot.get("desired_connected")
                    and now_wall - float(robot["missing_since"]) >= FLEET_LOST_GRACE):
                robots.pop(rid, None)

        if fresh_only:
            return [dict(robot) for rid, robot in robots.items() if rid in discovered_ids and not robot.get("stale")]
        return [dict(robot) for robot in robots.values()]


def robot_list() -> list[dict[str, Any]]:
    _sync_robot_connection_flags()
    with _state_lock:
        now_wall = time.time()
        expired_ids = [rid for rid, robot in robots.items() if not robot.get("connected") and not robot.get("desired_connected") and robot.get("status") == "lost" and float(robot.get("missing_since", 0) or 0) and now_wall - float(robot.get("missing_since", 0) or 0) >= FLEET_LOST_GRACE]
        for rid in expired_ids:
            robots.pop(rid, None)

        # Fleet UI is LAN-only and must show one physical robot once. Use the
        # LAN IPv4 address as the deduplication key and prefer an auto-discovered
        # Windows-worker record over a manual-IP alias for the same robot.
        by_ip: dict[str, dict[str, Any]] = {}
        for robot in robots.values():
            row = dict(robot)
            ip = str(row.get("address") or row.get("ip") or "").strip()
            if not ip:
                continue
            methods = [str(x) for x in (row.get("discovery_method") or [])]
            is_lan = bool(ip and (
                row.get("discovery") in {"windows_worker", "remembered", "manual_ip"}
                or "windows_worker" in methods or "mdns" in methods or "lan" in methods
                or "manual_ip" in methods or "remembered" in methods
                or row.get("desired_connected")
            ))
            if not is_lan:
                continue
            previous = by_ip.get(ip)
            if previous is None:
                by_ip[ip] = row
                continue
            def rank(item: dict[str, Any]) -> tuple[int, int, int, int]:
                item_methods = [str(x) for x in (item.get("discovery_method") or [])]
                auto = int(item.get("discovery") == "windows_worker" or "windows_worker" in item_methods or "mdns" in item_methods or "lan" in item_methods)
                connected_score = int(bool(item.get("connected")))
                named = int(str(item.get("name") or "").strip().lower() not in {"", "alpha mini"})
                online_score = int(bool(item.get("online") or item.get("status") == "connected"))
                return connected_score, auto, online_score, named
            winner = row if rank(row) > rank(previous) else previous
            loser = previous if winner is row else row
            winner_methods = list(dict.fromkeys([*(winner.get("discovery_method") or []), *(loser.get("discovery_method") or [])]))
            winner["discovery_method"] = winner_methods
            if not winner.get("worker_port") and loser.get("worker_port"):
                winner["worker_port"] = loser.get("worker_port")
            # Do not copy live connection state across distinct robot identities.
            by_ip[ip] = winner

        result = []
        for row in by_ip.values():
            last_seen_at = float(row.get("last_seen_at", 0) or 0)
            missing_since = float(row.get("missing_since", 0) or 0)
            row["last_seen_seconds_ago"] = round(max(0.0, now_wall - last_seen_at), 1) if last_seen_at else None
            row["missing_seconds"] = round(max(0.0, now_wall - missing_since), 1) if missing_since else 0.0
            result.append(row)
        result.sort(key=lambda item: (str(item.get("ip") or item.get("address") or ""), str(item.get("name") or "")))
        return result


def _read_known_robots() -> list[dict[str, Any]]:
    if not KNOWN_ROBOTS_PATH.is_file():
        return []
    try:
        payload = json.loads(KNOWN_ROBOTS_PATH.read_text(encoding="utf-8-sig"))
        items = payload.get("robots") if isinstance(payload, dict) else []
        return [dict(x) for x in (items or []) if isinstance(x, dict)]
    except Exception as exc:
        log.warning("Could not read known robots: %s", exc)
        return []


def _write_known_robots(items: list[dict[str, Any]]) -> None:
    try:
        KNOWN_ROBOTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = KNOWN_ROBOTS_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps({"schema": 1, "robots": items}, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, KNOWN_ROBOTS_PATH)
    except Exception as exc:
        log.warning("Could not persist known robots: %s", exc)


def _remember_robot(robot: dict[str, Any], *, desired_connected: bool = True) -> None:
    address = str(robot.get("address") or robot.get("ip") or "").strip()
    if not address:
        return
    name = str(robot.get("name") or "Alpha Mini")[:100]
    row = {
        "name": name,
        "address": address,
        "port": 8800,
        "type": str(robot.get("type") or "")[:100],
        "server": str(robot.get("server") or "")[:100],
        "desired_connected": bool(desired_connected),
        "updated_at": time.time(),
    }
    if robot.get("volume") is not None:
        try:
            row["volume"] = max(0, min(int(robot.get("volume")), 100))
        except (TypeError, ValueError):
            pass
    with _known_robots_lock:
        items = _read_known_robots()
        # One physical robot should have one remembered target. A successful
        # connection with the same EDU name but a new DHCP address replaces
        # the stale address automatically.
        kept = []
        for item in items:
            same_address = str(item.get("address") or "") == address
            same_name = name and str(item.get("name") or "") == name
            if same_address or same_name:
                continue
            kept.append(item)
        kept.append(row)
        _write_known_robots(kept[-32:])


def _restore_known_robots() -> None:
    now = time.time()
    restored = 0
    with _known_robots_lock:
        items = _read_known_robots()
    with _state_lock:
        for item in items:
            # Remember identity for display/discovery only. A previous session never
            # grants permission to reconnect after a restart; the operator must press Connect.
            address = str(item.get("address") or "").strip()
            if not address:
                continue
            name = str(item.get("name") or "Alpha Mini")[:100]
            rid = _robot_id(name, address, 8800)
            existing = robots.get(rid, {})
            robots[rid] = {
                **existing,
                "robot_id": rid,
                "name": name,
                "address": address,
                "ip": address,
                "port": 8800,
                "type": str(item.get("type") or "")[:100],
                "server": str(item.get("server") or "")[:100],
                "alpha_mini": True,
                "model": "Alpha Mini",
                "discovery": "remembered",
                "discovery_method": list(dict.fromkeys([*(existing.get("discovery_method") or []), "remembered"])),
                "connected": False,
                "online": False,
                "status": "remembered",
                "health_state": "OFFLINE",
                "desired_connected": False,
                "volume": item.get("volume"),
                "next_reconnect_at": 0.0,
                "last_health_at": now,
            }
            restored += 1
    if restored:
        log.info("Restored %s remembered Alpha Mini target(s)", restored)
        _publish_event("robots")


def connect_robot(robot: dict[str, Any]) -> bool:
    address = str(robot.get("address") or robot.get("ip") or "").strip()
    if not address:
        return False
    with _connect_lock_for_address(address):
        return _connect_robot_locked(robot)


def _connect_robot_locked(robot: dict[str, Any]) -> bool:
    """Connect one Alpha Mini through its own worker/SDK/WebSocket session."""
    address = str(robot.get("address") or robot.get("ip") or "").strip()
    if not address:
        return False
    name = str(robot.get("name") or "Alpha Mini")[:100]
    source_rid = str(robot.get("robot_id") or "").strip()
    rid = _robot_id(name, address, 8800)
    if source_rid and source_rid != rid:
        with _state_lock:
            stale = robots.pop(source_rid, None)
            if stale:
                robots[rid] = {**stale, **robots.get(rid, {})}
    payload = {
        "name": name,
        "address": address,
        "port": 8800,
        "type": str(robot.get("type", ""))[:100],
        "server": str(robot.get("server", ""))[:100],
    }
    slot: dict[str, Any] | None = None
    error = None
    with _state_lock:
        current = robots.get(rid, {})
        current["health_state"] = "CONNECTING"
        current["last_health_at"] = time.time()
        current["desired_connected"] = True
        robots[rid] = current
    _publish_event("robots")
    try:
        slot = _allocate_worker(rid, address)
        existing_status = _worker_status(slot, timeout=1.5) or {}
        existing_device = existing_status.get("device") or {}
        existing_address = str(existing_device.get("address") or "").strip()
        if existing_status.get("connected") and existing_address == address:
            ok = True
            error = None
            log.debug("Reusing healthy worker port=%s address=%s", slot.get("port"), address)
        else:
            result = worker_request_at(
                slot["base_url"], "/api/connect", method="POST", payload=payload,
                timeout=ALPHA_WORKER_CONNECT_TIMEOUT,
            )
            ok = bool(result.get("connected"))
            error = result.get("error")
    except Exception as exc:
        ok = False
        error = str(exc)
    if slot is not None:
        _release_slot_reservation(slot, keep_assignment=ok)
    with _state_lock:
        current = robots.get(rid, {})
        robots[rid] = {
            **current,
            **robot,
            "robot_id": rid,
            "name": name,
            "address": address,
            "ip": address,
            "port": 8800,
            "connected": ok,
            "status": "connected" if ok else "error",
            "health_state": "READY" if ok else "DEGRADED",
            "last_health_at": time.time(),
            "consecutive_failures": 0 if ok else int(current.get("consecutive_failures", 0) or 0) + 1,
            "last_health_error": None if ok else (error or "Windows SDK connect failed"),
            "desired_connected": True,
            "worker_port": slot.get("port") if ok and slot else None,
        }
        if ok:
            robots[rid]["reconnect_attempts"] = 0
            robots[rid]["next_reconnect_at"] = 0.0
            robots[rid]["last_reconnect_error"] = None
    if ok:
        # The previous persisted slider value is not the real robot volume.
        # Never overwrite Android volume during connection without a user action.
        with _state_lock:
            if rid in robots:
                robots[rid]["volume"] = None
                robots[rid]["volume_verified"] = False
        with _state_lock:
            remembered = dict(robots.get(rid) or robot)
        _remember_robot({**remembered, "name": name, "address": address, "ip": address}, desired_connected=True)
        global _last_device
        _last_device = {"name": name, "address": address, "port": 8800}
        set_state(is_connected=True, device=_last_device, error=None)
        log.info("Robot connected address=%s worker=%s", address, slot.get("port") if slot else "?")
    else:
        set_state(error=error or "Windows SDK connect failed")
        log.warning("Robot connect failed address=%s error=%s", address, error)
    _publish_event("robots")
    return ok


def connect_robot_by_ip(host: str, port: int | None = None, name: str = "Alpha Mini") -> tuple[bool, dict[str, Any]]:
    """Register a manual IPv4 robot and connect it through the worker pool."""
    try:
        address = str(ipaddress.ip_address(host))
    except ValueError as exc:
        raise ValueError("IP phải là địa chỉ IPv4 hợp lệ") from exc
    if ipaddress.ip_address(address).version != 4:
        raise ValueError("Chỉ hỗ trợ IPv4 cho Connect by IP")
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("Port phải nằm trong khoảng 1-65535")
    # Alpha Mini SDK control endpoint is TCP 8800. mDNS SRV ports are discovery metadata only.
    robot_id = _robot_id(name[:100] or "Alpha Mini", address, 8800)
    robot = {
        "robot_id": robot_id,
        "name": name[:100] or "Alpha Mini",
        "address": address,
        "ip": address,
        "port": 8800,
        "type": "",
        "server": "",
        "discovery": "manual_ip",
        "discovery_method": ["manual_ip"],
        "alpha_mini": True,
        "model": "Alpha Mini",
        "status": "discovered",
        "connected": False,
    }
    with _state_lock:
        robots[robot_id] = {**robots.get(robot_id, {}), **robot}
    ok = connect_robot(robots[robot_id])
    with _state_lock:
        return ok, dict(robots[robot_id])


def _auto_reconnect_one(robot_id: str) -> None:
    try:
        with _state_lock:
            snapshot = dict(robots.get(robot_id) or {})
        if not snapshot or not snapshot.get("desired_connected"):
            return
        ok = connect_robot(snapshot)
        now = time.time()
        with _state_lock:
            row = robots.get(robot_id)
            if row is None:
                return
            row["last_reconnect_attempt_at"] = now
            if ok:
                row["reconnect_attempts"] = 0
                row["next_reconnect_at"] = 0.0
                row["health_state"] = "READY"
                row["last_reconnect_error"] = None
                row["last_recovered_at"] = now
                row["reconnect_success_count"] = int(row.get("reconnect_success_count", 0) or 0) + 1
            else:
                attempts = int(row.get("reconnect_attempts", 0) or 0) + 1
                delay = min(RECONNECT_MAX_DELAY, RECONNECT_BASE_DELAY * (2 ** min(attempts - 1, 8)))
                row["reconnect_attempts"] = attempts
                delay = min(RECONNECT_MAX_DELAY, delay * random.uniform(0.85, 1.15))
                row["next_reconnect_at"] = now + delay
                row["health_state"] = "RECONNECTING"
                row["last_reconnect_error"] = row.get("last_health_error") or "Reconnect failed"
                log.warning("Auto reconnect failed robot=%s attempt=%s next_in=%.1fs", robot_id, attempts, delay)
    finally:
        with _reconnect_lock:
            _reconnect_inflight.discard(robot_id)
        _publish_event("robots")

def _schedule_auto_reconnect() -> None:
    if not AUTO_RECONNECT:
        return
    now = time.time()
    with _state_lock:
        candidates = [
            rid for rid, row in robots.items()
            if row.get("desired_connected")
            and not row.get("connected")
            and str(row.get("address") or row.get("ip") or "").strip()
            and str(row.get("health_state") or "").upper() in {"RECONNECTING", "DEGRADED", "OFFLINE", "DISCOVERED"}
            and float(row.get("next_reconnect_at", 0) or 0) <= now
        ]
    for rid in candidates:
        with _reconnect_lock:
            if rid in _reconnect_inflight or len(_reconnect_inflight) >= max(1, int(os.getenv("ALPHA_MINI_MAX_PARALLEL_RECONNECT", "3"))):
                continue
            _reconnect_inflight.add(rid)
        with _state_lock:
            if rid in robots:
                robots[rid]["health_state"] = "RECONNECTING"
                robots[rid]["last_reconnect_scheduled_at"] = now
        threading.Thread(target=_auto_reconnect_one, args=(rid,), name=f"alpha-reconnect-{rid[:8]}", daemon=True).start()


def _mark_robot_connection_lost(robot_id: str, reason: str = "Robot SDK connection lost") -> None:
    now = time.time()
    changed = False
    with _state_lock:
        row = robots.get(robot_id)
        if row is None:
            return
        was_connected = bool(row.get("connected"))
        previous_health = str(row.get("health_state") or "").upper()
        row["connected"] = False
        row["online"] = False
        row["status"] = "lost"
        row["last_health_at"] = now
        row["last_health_error"] = str(reason or "Robot SDK connection lost")[:300]
        row["missing_since"] = float(row.get("missing_since", 0) or now)
        wants_reconnect = bool(row.get("desired_connected", False)) and AUTO_RECONNECT
        row["health_state"] = "RECONNECTING" if wants_reconnect else "OFFLINE"
        if wants_reconnect:
            current_next = float(row.get("next_reconnect_at", 0) or 0)
            if current_next <= 0:
                row["next_reconnect_at"] = now
        if was_connected:
            row["reconnect_count"] = int(row.get("reconnect_count", 0) or 0) + 1
        changed = was_connected or previous_health not in {"RECONNECTING", "OFFLINE"}
    if changed:
        log.warning("Robot transport lost robot=%s reason=%s", robot_id, reason)
        _publish_event("robots")
    _schedule_auto_reconnect()


def _slot_for_robot(robot_id: str, *, verify: bool = True) -> dict[str, Any] | None:
    with _state_lock:
        robot = robots.get(robot_id)
        address = str((robot or {}).get("address") or (robot or {}).get("ip") or "")
    matched = None
    with _worker_pool_lock:
        for slot in _worker_slots.values():
            if slot.get("robot_id") == robot_id or (address and slot.get("address") == address):
                matched = slot
                if not verify:
                    return slot
                status = _worker_status(slot, timeout=1.2)
                if status and status.get("connected"):
                    return slot
                reason = "Worker unavailable"
                if isinstance(status, dict):
                    reason = str(status.get("last_error") or status.get("error") or reason)
                elif slot.get("last_health_error"):
                    reason = str(slot.get("last_health_error"))
                break
    if matched is not None and verify:
        _mark_robot_connection_lost(robot_id, reason)
    return None


_education_sessions: dict[str, education.Session] = {}
_education_lock = threading.RLock()

def _education_session(robot_id: str) -> education.Session:
    with _education_lock:
        if robot_id not in _education_sessions:
            _education_sessions[robot_id] = education.Session(robot_id, require_lesson_scope=True)
        return _education_sessions[robot_id]

def _education_id(value: Any) -> str:
    rid = str(value or "web")
    if rid != "web" and rid not in robots:
        raise ValueError("Không tìm thấy robot")
    return rid

def _education_busy(rid: str) -> bool:
    from .listening_media import is_active
    if is_active(rid):return True
    with _assistant_sessions_lock:
        thread = _assistant_threads.get(rid)
        return bool(thread and thread.is_alive())

def _education_state(rid: str) -> dict[str, Any]:
    e = _education_session(rid)
    status = _assistant_status(rid) if rid != "web" else {}
    return dict(robot_id=rid, session_id=e.sid, scope=dict(e.scope), assistant=status,
                voice_engine="whisper-small", direct_conversation=True, server_time=time.time())

def _assistant_session(robot_id: str) -> dict[str, Any]:
    with _assistant_sessions_lock:
        session = _assistant_sessions.get(robot_id)
        if session is None:
            session = {
                "robot_id": robot_id,
                "running": False,
                "phase": "idle",
                "wake_word": str(_assistant_config.get("wake_word") or "hello mini"),
                "last_heard": "",
                "last_user_text": "",
                "last_reply": "",
                "last_error": None,
                "asr_diagnostics": {},
                "updated_at": time.time(),
                "turn_count": 0,
                "history": [],
            }
            _assistant_sessions[robot_id] = session
        return session


def _assistant_update(robot_id: str, **changes: Any) -> dict[str, Any]:
    with _assistant_sessions_lock:
        session = _assistant_session(robot_id)
        now = time.time()
        if changes.get("phase", session.get("phase")) != session.get("phase"):
            session["phase_started_at"] = now
        session.update(changes)
        if changes.get("last_qa_seconds") is not None and session.get("turn_started_at"):
            session["last_qa_ready_seconds"] = round(max(0, now - session["turn_started_at"]), 2)
        elif "last_qa_seconds" in changes:
            session["last_qa_ready_seconds"] = None
        session["updated_at"] = now
        snapshot = dict(session)
    _publish_event("assistant", {"robot_id": robot_id, "phase": snapshot.get("phase"), "running": bool(snapshot.get("running"))})
    return snapshot






def _robot_auto_listen(robot_id: str) -> bool:
    # Listening is always explicitly started by the operator.
    return False




def _assistant_fleet_status() -> dict[str, Any]:
    fleet = robot_list()
    rows = []
    running_count = 0
    for robot in fleet:
        rid = str(robot.get("robot_id") or "")
        if not rid:
            continue
        status = _assistant_status(rid)
        running = bool(status.get("running"))
        running_count += int(running)
        rows.append({
            "robot_id": rid,
            "name": robot.get("name") or "Alpha Mini",
            "address": robot.get("address") or robot.get("ip") or "",
            "connected": bool(robot.get("connected")),
            "worker_port": robot.get("worker_port"),
            "auto_listen": _robot_auto_listen(rid),
            "assistant": status,
        })
    return {
        "robots": rows,
        "robot_count": len(rows),
        "connected_count": sum(1 for row in rows if row["connected"]),
        "running_count": running_count,
        "worker_pool_size": ALPHA_WORKER_POOL_SIZE,
    }


def _assistant_clear_history(robot_id: str) -> dict[str, Any]:
    """Clear only conversation context for one robot.

    Connection, worker assignment, auto-listen and the current assistant thread
    are intentionally preserved so clearing history never stops Hello Mini.
    """
    rid = str(robot_id)
    e = _education_session(rid)
    with e.lock:
        if _education_busy(rid):
            raise RuntimeError("Dừng nghe trước khi tạo hội thoại mới.")
        e.reset()
    with _assistant_sessions_lock:
        session = _assistant_session(rid)
        session["history"] = []
        session["turn_count"] = 0
        session["last_heard"] = ""
        session["last_user_text"] = ""
        session["last_reply"] = ""
        session["asr_diagnostics"] = {}
        session["last_response_id"] = None
        session["active_dance"] = None
        session["last_error"] = None
        session["updated_at"] = time.time()
        snapshot = dict(session)
        snapshot.pop("history", None)
        thread = _assistant_threads.get(rid)
        snapshot["running"] = bool(snapshot.get("running") and thread and thread.is_alive())
        snapshot["auto_listen"] = _robot_auto_listen(rid)
    _publish_event(
        "assistant",
        {
            "robot_id": rid,
            "phase": snapshot.get("phase"),
            "running": bool(snapshot.get("running")),
            "history_cleared": True,
        },
    )
    log.info("Assistant history cleared robot=%s running=%s phase=%s", rid, snapshot.get("running"), snapshot.get("phase"))
    return snapshot


def _assistant_status(robot_id: str) -> dict[str, Any]:
    with _assistant_sessions_lock:
        session = dict(_assistant_session(robot_id))
        session.pop("history", None)
        thread = _assistant_threads.get(robot_id)
        session["running"] = bool(session.get("running") and thread and thread.is_alive())
        session["auto_listen"] = _robot_auto_listen(robot_id)
        session["ui_state"] = _assistant_ui_state(session)
        return session


def _assistant_ui_state(snapshot: dict[str, Any]) -> dict[str, str]:
    """Student-facing state; an SDK ACK never proves audible Vietnamese quality."""
    phase = str(snapshot.get("phase") or "idle")
    running = bool(snapshot.get("running"))
    last_error = str(snapshot.get("last_error") or "").strip()[:180]
    tts_status = str(snapshot.get("last_tts_status") or "")
    if phase == "waiting_robot":
        state = ("waiting_robot", "Đang chờ kết nối Alpha Mini", "warning",
                 "Kiểm tra robot đã bật và cùng mạng LAN với máy tính.")
    elif phase == "waiting_wake" and running:
        state = ("wake", "Đang chờ Hello Mini", "listening",
                 "Nói ‘Hello Mini’ để robot bắt đầu nghe câu hỏi.")
    elif phase == "wake_ack" and running:
        state = ("wake_ack", "Robot đã nhận từ đánh thức", "listening",
                 "Robot đang xác nhận, sau đó sẽ nghe câu hỏi.")
    elif phase == "listening_command" and running:
        state = ("listening", "Đang lắng nghe câu hỏi", "listening",
                 "Nói câu hỏi bằng tiếng Việt, gần micro robot.")
    elif phase == "thinking":
        state = ("thinking", "Đang tìm câu trả lời", "busy",
                 "Đang đối chiếu câu hỏi với tài liệu KB/RAG.")
    elif phase == "speaking":
        state = ("speaking", "Đang gửi lời nói tới robot", "busy",
                 "Vui lòng không nói chồng lên robot.")
    elif phase == "stopping":
        state = ("stopping", "Đang dừng thu âm", "busy",
                 "Chờ lệnh dừng được SDK xử lý.")
    elif last_error or phase == "error":
        state = ("error", "Chưa hoàn tất lượt tương tác", "error",
                 last_error or "Hãy kiểm tra kết nối và thử lại.")
    elif tts_status == "completion_unconfirmed":
        state = ("tts_unconfirmed", "Chưa xác nhận phát âm thanh", "warning",
                 "Kiểm tra âm lượng và kết nối trước khi nhấn Đọc lại.")
    elif tts_status == "delivery_unconfirmed":
        state = ("tts_sent_unconfirmed", "Đã gửi lời nói, chưa xác nhận âm thanh", "warning",
                 "Hãy kiểm tra robot đã đọc xong rồi bật nghe lại.")
    elif tts_status == "sdk_ack_confirmed":
        state = ("tts_ack", "SDK đã xác nhận lệnh phát", "ready",
                 "Cần nghe trực tiếp để kiểm tra phát âm tiếng Việt.")
    else:
        state = ("idle", "Sẵn sàng học cùng AlphaMini", "ready",
                 "Chọn thiết bị hoặc nhập câu hỏi để bắt đầu.")
    return dict(zip(("step", "label", "severity", "hint"), state))


def _assistant_extract_after_wake(text: str, wake_word: str) -> str | None:
    """Match the wake phrase robustly against common on-robot ASR errors."""
    text = str(text or "").strip()
    wake_word = str(wake_word or "hello mini").strip()
    words = [w for w in re.split(r"\s+", wake_word) if w]
    if not text or not words:
        return None

    pattern = r"\b" + r"[\s,._\-]+".join(re.escape(word) for word in words) + r"\b"
    match = re.search(pattern, text, flags=re.IGNORECASE)
    if match:
        return text[match.end():].strip(" \t\r\n,.;:!?-")

    def norm(value: str) -> str:
        value = "".join(
            ch for ch in unicodedata.normalize("NFD", value.lower())
            if unicodedata.category(ch) != "Mn"
        )
        return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", value)).strip()

    heard_norm = norm(text)
    wake_norm = norm(wake_word)
    if not heard_norm or not wake_norm:
        return None

    # A standalone Hello or a Vietnamese "Chào Mini" is not the wake word.
    # Require the full English phrase, with only narrow ASR spelling variants.
    wake_aliases = {
        wake_norm,
        "helo mini", "halo mini", "yellow mini", "hello minnie",
        "hello minni", "hello mini", "hello mimi",
    }
    heard_tokens = heard_norm.split()
    # Require both wake-word components. A generic "Hello" from a laptop
    # speaker or a classroom must never activate the robot's QA microphone.
    target_len = max(1, len(wake_norm.split()))
    candidates: list[str] = []
    for size in {target_len, target_len + 1}:
        if len(heard_tokens) < size:
            continue
        for i in range(len(heard_tokens) - size + 1):
            candidates.append(" ".join(heard_tokens[i:i + size]))

    for candidate in candidates:
        if candidate in wake_aliases:
            return ""
        if SequenceMatcher(None, candidate, wake_norm).ratio() >= 0.86:
            return ""

    if len(heard_tokens) >= 2 and len(words) >= 2:
        target0, target1 = norm(words[0]), norm(words[1])
        for i in range(len(heard_tokens) - 1):
            a, b = heard_tokens[i], heard_tokens[i + 1]
            if (
                SequenceMatcher(None, a, target0).ratio() >= 0.68
                and SequenceMatcher(None, b, target1).ratio() >= 0.62
            ):
                return ""
    return None


class RobotConnectionLost(RuntimeError):
    """Raised when the robot SDK transport is no longer usable."""


def _assistant_asr(
    slot: dict[str, Any],
    time_limit_ms: int,
    asr_text: str = "",
    *,
    wake_bias: bool = False,
) -> str:
    try:
        result = worker_request_at(
            slot["base_url"],
            "/api/speech/recognise",
            method="POST",
            payload={
                "time_limit_ms": int(time_limit_ms),
                "asr_text": str(asr_text or "")[:120],
                "stop_tts_before": not bool(wake_bias),
            },
            timeout=max(20.0, time_limit_ms / 1000.0 + 18.0),
        )
        return str(result.get("text") or "").strip()
    except HTTPError as exc:
        details: dict[str, Any] = {}
        try:
            details = json.loads(exc.read() or b"{}")
        except Exception:
            details = {}
        sdk_status = str(details.get("sdk_status") or "").strip().lower()
        error = str(details.get("error") or "").strip()
        # A bounded ASR window ending without speech is normal while waiting
        # for the wake word. Only this case is swallowed.
        if exc.code == 502 and sdk_status == "timeout":
            return ""
        if exc.code == 502 and sdk_status == "send_failed":
            # Some Alpha Mini firmware transiently rejects a new ASR start while
            # the SDK WebSocket itself is still healthy. Verify transport before
            # tearing down the robot session.
            try:
                worker_status = worker_request_at(slot["base_url"], "/api/status", timeout=1.5)
            except Exception:
                worker_status = {}
            if worker_status.get("connected"):
                log.info("Transient ASR send_failed on worker=%s; transport is still connected", slot.get("port"))
                time.sleep(0.5)
                return ""
        # Do not mistake transport failure for silence. Let the assistant loop
        # enter waiting_robot and reconnect before opening another ASR window.
        if exc.code in (409, 502, 503) or sdk_status in {"send_failed", "disconnected", "not_connected"}:
            raise RobotConnectionLost(error or sdk_status or f"Worker HTTP {exc.code}") from exc
        raise
    except (URLError, TimeoutError, ConnectionError, OSError) as exc:
        raise RobotConnectionLost(str(exc)) from exc



def _assistant_command_asr(slot: dict[str, Any], time_limit_ms: int, robot_id: str | None = None, *, wake: bool = False) -> str:
    """Use the single local Whisper service for both wake and learning speech."""
    if ALPHA_MULTILINGUAL_ASR_ENABLED:
        try:
            with _assistant_config_lock:
                asr_language = str(_assistant_config.get("asr_language") or "auto")
                lesson_mode = str(_assistant_config.get("asr_lesson_mode") or "general")
                vocabulary = str(_assistant_config.get("asr_vocabulary") or "")
            if robot_id:
                asr_language = str(_assistant_status(robot_id).get("asr_language") or asr_language)
                if not wake and asr_language == "auto" and not vocabulary and lesson_mode == "general":
                    from .asr_context import scoped_asr_hotwords
                    session = _education_session(robot_id)
                    with session.lock:
                        scope = dict(session.scope)
                    vocabulary = scoped_asr_hotwords(scope)
                    if vocabulary:
                        lesson_mode = "vocabulary"
            if wake:
                # The fixed wake phrase retains the English-only decoder.
                asr_language, lesson_mode, vocabulary = "en", "general", ""
            if robot_id:
                _assistant_update(robot_id, capture_started_at=time.time(),
                                  capture_window_ms=int(time_limit_ms), capture_kind="wake" if wake else "question")
            result = worker_request_at(
                slot["base_url"],
                "/api/speech/recognise-multilingual",
                method="POST",
                payload={
                    "time_limit_ms": int(time_limit_ms),
                    "initial_prompt": "" if wake else ALPHA_ASR_EDUCATION_CONTEXT,
                    "wake_only": bool(wake),
                    "language": asr_language,
                    "lesson_mode": lesson_mode,
                    "hotwords": vocabulary if lesson_mode in {"alphabet", "vocabulary"} else "",
                },
                timeout=max(75.0, time_limit_ms / 1000.0 + 65.0),
            )
            # An ASR job may only originate from a verified PCM upload from
            # the connected Alpha Mini. Never accept a PC mic or a different
            # robot's audio as this robot's conversation.
            if result.get("captured") and int(result.get("audio_bytes") or 0) > 0:
                robot_address = str(slot.get("address") or "").strip()
                origin = str(result.get("audio_source") or "")
                source_ip = str(result.get("source_robot_ip") or "")
                if (not result.get("source_verified") or origin != "robot_mic_pcm"
                        or (robot_address and source_ip != robot_address)
                        or not source_ip):
                    raise RuntimeError("Nguồn âm thanh chưa xác minh là micro Alpha Mini đang kết nối.")
            raw_transcript = str(result.get("text") or "").strip()
            from .spoken_numbers import normalize_education_numbers
            text, number_conversions = (
                (raw_transcript, []) if wake
                else normalize_education_numbers(raw_transcript)
            )
            if robot_id:
                stats = result.get("voice_stats") or {}
                if not isinstance(stats, dict):
                    stats = {}
                _assistant_update(robot_id, asr_diagnostics={
                    "source": "whisper",
                    "raw_transcript": raw_transcript[:400],
                    "number_conversions": number_conversions[:16],
                    "audio_source": str(result.get("audio_source") or "unknown"),
                    "source_robot_ip": str(result.get("source_robot_ip") or ""),
                    "source_verified": bool(result.get("source_verified")),
                    "capture_phase": "wake" if wake else "question",
                    "status": "accepted" if text and result.get("ok") else "rejected" if result.get("ok") else "error",
                    "language": str(result.get("language") or ""),
                    "language_probability": float(result.get("language_probability") or 0.0),
                    "requested_language": str(result.get("requested_language") or ""),
                    "lesson_mode": str(result.get("lesson_mode") or ""),
                    "record_seconds": round(float(result.get("record_seconds") or 0.0), 2),
                    "transcribe_seconds": round(float(result.get("transcribe_seconds") or 0.0), 2),
                    "elapsed_seconds": round(float(result.get("elapsed_seconds") or 0.0), 2),
                    "audio_bytes": int(result.get("audio_bytes") or 0),
                    "speech_ms": round(float(stats.get("speech_ms") or 0.0), 1),
                    "vad_end_gap_ms": stats.get("vad_end_gap_ms"),
                    "vad_start_gap_ms": stats.get("vad_start_gap_ms"),
                    "filtered_seconds": stats.get("filtered_seconds"),
                    "preprocess_seconds": stats.get("preprocess_seconds"),
                    "mean_segment_logprob": stats.get("mean_segment_logprob"),
                    "mixed_candidate": str(stats.get("mixed_candidate") or "")[:40],
                    "mixed_original": str(stats.get("mixed_original") or "")[:380],
                    "max_no_speech_probability": stats.get("max_no_speech_probability"),
                    "rms": round(float(stats.get("rms") or 0.0), 5),
                    "peak": round(float(stats.get("peak") or 0.0), 5),
                    "rejected_reason": str(result.get("rejected_reason") or ("Whisper returned no text" if result.get("ok") and not text else ""))[:140],
                    "error": str(result.get("error") or "")[:180],
                    "updated_at": time.time(),
                })
            if result.get("ok"):
                if not text and result.get("rejected_reason"):
                    log.info("Assistant ASR rejected speech worker=%s reason=%s stats=%s",
                             slot.get("port"), result.get("rejected_reason"), result.get("voice_stats"))
                log.info(
                    "Assistant multilingual ASR worker=%s lang=%s chars=%d record=%.2fs transcribe=%.2fs total=%.2fs",
                    slot.get("port"), result.get("language"), len(text),
                    float(result.get("record_seconds") or 0.0),
                    float(result.get("transcribe_seconds") or 0.0),
                    float(result.get("elapsed_seconds") or 0.0),
                )
                return text
            if result.get("captured"):
                log.warning("Multilingual ASR captured audio but failed: %s", result.get("error"))
                raise RuntimeError("Lỗi truyền/nhận dạng audio: "+str(result.get("error") or "unknown"))
            raise RuntimeError("Lỗi chuẩn bị microphone: "+str(result.get("error") or "unknown"))
        except HTTPError as exc:
            details: dict[str, Any] = {}
            try:
                details = json.loads(exc.read() or b"{}")
            except Exception:
                details = {}
            captured = bool(details.get("captured"))
            if captured:
                log.warning(
                    "Multilingual ASR HTTP %s after audio capture: %s",
                    exc.code, details.get("error") or "unknown error",
                )
                raise RuntimeError("Lỗi audio sau thu âm: "+str(details.get("error") or exc.code)) from exc
            raise RuntimeError("Lỗi ASR: "+str(details.get("error") or exc.code)) from exc
        except Exception as exc:
            raise RuntimeError("Không thể nhận giọng nói: "+str(exc)) from exc
    raise RuntimeError("Whisper Small chưa bật. Hãy khởi động dịch vụ ASR của Base.")


def _assistant_wake_source_from_heard(heard: str, wake_word: str, wake_mode: str) -> str | None:
    """Return how the wake phase was activated, without treating it as a command.

    Wake and command capture are deliberately separate turns:
    1) hear the configured wake phrase,
    2) acknowledge it through the robot speaker,
    3) open a fresh ASR window for the user's actual question.

    This prevents text spoken in the wake window from skipping the visible
    LISTENING state or being sent to the AI before the acknowledgement sound.
    """
    heard = str(heard or "").strip()
    if not heard:
        return None
    explicit = _assistant_extract_after_wake(heard, wake_word)
    if explicit is not None:
        return "phrase"
    if str(wake_mode or "").lower() == "native_or_phrase":
        return "native_wake"
    return None












def _assistant_play_wake_ack(slot: dict[str, Any], stop_event: threading.Event) -> bool:
    """Acknowledge Vietnamese wake without playing English firmware phrases.

    Vendor local wakeup_2 plays "I'm here", so don't use it. The SDK voice
    may not pronounce Vietnamese correctly (firmware publishes en_US/ru_RU);
    log an unconfirmed TTS result rather than claiming a successful voice.
    """
    if stop_event.is_set():
        return False
    ack_text = "Mình đang nghe đây."
    try:
        job = worker_request_at(
            slot["base_url"], "/api/tts", method="POST",
            payload={"text": ack_text, "reliable": True}, timeout=8,
        )
        confirmed = _assistant_wait_for_tts_completion(
            slot, job, ack_text, stop_event, strict=True
        )
        if not confirmed:
            log.warning("Alpha Mini Vietnamese wake ACK not confirmed by SDK")
    except Exception as exc:
        log.warning("Alpha Mini Vietnamese wake ACK failed: %s", exc)
        return False
    # Transport failure cannot establish that the speaker is idle.
    return confirmed and not stop_event.wait(0.35)


def _assistant_tts_wait_seconds(text: str) -> float:
    """Estimate spoken duration conservatively so ASR never cuts the reply short."""
    value = str(text or "").strip()
    if not value:
        return 0.0
    words = re.findall(r"[A-Za-z0-9']+", value)
    punctuation = len(re.findall(r"[,.!?;:]", value))
    # ~145 spoken words/minute plus synthesis/startup and punctuation pauses.
    estimate = 1.35 + (len(words) / 2.4) + (punctuation * 0.18)
    return max(3.4, min(60.0, estimate))


def _assistant_wait_for_tts_completion(slot: dict[str, Any], job: dict[str, Any], text: str, stop_event: threading.Event, *, strict: bool = False) -> bool:
    """Wait until the reliable worker TTS command really finishes playing."""
    try:
        target_sequence = int(job.get("sequence") or 0)
    except (TypeError, ValueError):
        target_sequence = 0
    fallback = _assistant_tts_wait_seconds(text)
    deadline = time.monotonic() + max(fallback + 12.0, 20.0)
    if target_sequence <= 0:
        return False if strict else not stop_event.wait(fallback + 0.45)
    while time.monotonic() < deadline:
        if stop_event.wait(0.15):
            return False
        try:
            metrics = worker_request_at(slot["base_url"], "/api/metrics", timeout=2.0)
            last = metrics.get("last_command") or {}
            last_sequence = int(last.get("sequence") or 0)
            if last_sequence >= target_sequence:
                if strict:
                    return last_sequence == target_sequence and last.get("name") == "tts" and last.get("result") is True and not last.get("error")
                return bool(last.get("result", True))
        except Exception:
            # If metrics are temporarily unavailable, keep waiting and use the
            # conservative duration fallback instead of re-arming ASR early.
            pass
    return False if strict else not stop_event.wait(0.1)










# A worker port may be reused after disconnecting one robot and connecting another.
_tts_no_ack_until: dict[tuple[str, str], float] = {}


def _tts_device(slot: dict[str, Any]) -> tuple[str, str]:
    return str(slot.get("base_url") or ""), str(slot.get("address") or slot.get("robot_id") or "")


def speak_education_answer(slot, text, stop_event):
    parts=education.speech_chunks(text)
    if not parts:return False
    # Sequential ACK: never enqueue a new chunk over an unfinished chunk.
    # Do not retry explicit firmware rejections or skip failed text.
    for index,part in enumerate(parts,1):
        if stop_event.is_set():return False
        job=worker_request_at(slot["base_url"],"/api/tts",method="POST",
                              payload={"text":part,"reliable":True},timeout=8)
        if not _assistant_wait_for_tts_completion(slot,job,part,stop_event,strict=True):
            log.warning("Education TTS stopped at chunk %d/%d (sequence=%s)",index,len(parts),job.get("sequence"))
            if not stop_event.is_set() and type(job.get("sequence")) is int and job["sequence"] > 0:
                try:
                    last = (worker_request_at(slot["base_url"], "/api/metrics", timeout=2).get("last_command") or {})
                    if (last.get("sequence") == job["sequence"] and last.get("name") == "tts"
                            and last.get("transport_mode") == "ack" and last.get("result") is False
                            and not last.get("error")):
                        _tts_no_ack_until[_tts_device(slot)] = time.monotonic() + 600.0
                except (OSError, RuntimeError, ValueError):
                    log.debug("Could not read the rejected TTS command from worker metrics")
            return False
        log.info("Education TTS acknowledged chunk %d/%d (%d chars)",index,len(parts),len(part))
    return True

def speak_education_answer_delivery(slot, text, stop_event) -> str:
    """Distinguish confirmed playback from unconfirmed transport delivery."""
    device = _tts_device(slot)
    base, _ = device
    if stop_event.is_set():
        return "completion_unconfirmed"
    if not base:
        # Preserve legacy error reporting for malformed worker configuration.
        confirmed = speak_education_answer(slot, text, stop_event)
        return "sdk_ack_confirmed" if confirmed else "completion_unconfirmed"
    if _tts_no_ack_until.get(device, 0.0) <= time.monotonic():
        confirmed = speak_education_answer(slot, text, stop_event)
        if confirmed:
            _tts_no_ack_until.pop(device, None)
            return "sdk_ack_confirmed"
        # This utterance may have been audible already. Change only future turns.
        return "completion_unconfirmed"
    parts = education.speech_chunks(text)
    if not parts:
        return "completion_unconfirmed"
    for part in parts:
        if stop_event.is_set():
            return "completion_unconfirmed"
        job = worker_request_at(base, "/api/tts", method="POST",
                                payload={"text": part, "reliable": False}, timeout=8)
        # Positive worker status proves only dispatch, never audible output.
        if not _assistant_wait_for_tts_completion(slot, job, part, stop_event, strict=True):
            return "completion_unconfirmed"
        if stop_event.wait(max(3.5, min(15.0, len(part) / 8.0 + 1.5))):
            return "completion_unconfirmed"
    return "delivery_unconfirmed"


def speak_education_answer_with_plan(slot,text,stop_event,telemetry=None):
    """Use an offline bilingual waveform for a real private robot; native SDK
    remains the route for English-only and legacy/manual commands."""
    from .local_bilingual_tts import deliver
    status=deliver(slot,text,telemetry,stop_event,worker_request_at)
    if status is not None:return status
    return speak_education_answer_delivery(slot,text,stop_event)


def _assistant_strip_wake_ack_echo(text: str) -> tuple[str, str]:
    """Remove Mini's own wake acknowledgement from the start of ASR text.

    Example: "I'm here! Dance for me." -> "Dance for me.". The filter is
    intentionally prefix-only so a user asking about the phrase later is not
    modified.
    """
    value = str(text or "").strip()
    if not value:
        return "", ""
    patterns = (
        r"^\s*i\s*['’]?m\s+here\b[\s,!.?:;\-–—]*",
        r"^\s*i\s+am\s+here\b[\s,!.?:;\-–—]*",
    )
    for pattern in patterns:
        match = re.match(pattern, value, flags=re.IGNORECASE)
        if match:
            cleaned = value[match.end():].strip()
            return cleaned, value[:match.end()].strip()
    return value, ""


def _assistant_low_quality_asr_reason(text: str) -> str:
    value = str(text or "").strip()
    if not value:
        return ""
    if "\ufffd" in value or any(c.isalpha() and not unicodedata.name(c, "").startswith("LATIN ") for c in value):
        return "unsupported script in Vietnamese/English transcript"
    tokens = re.findall(r"[^\W_]+", value, flags=re.UNICODE)
    if len(tokens) == 1 and len(tokens[0]) <= 1:
        return "single-character transcript"
    return ""


def _assistant_pathological_asr_reason(text: str) -> str:
    """Detect repeated-token ASR hallucinations before they enter chat history."""
    normalized_tokens = re.findall(r"[^\W_]+", str(text or "").casefold(), flags=re.UNICODE)
    count = len(normalized_tokens)
    if count > 45:
        return f"implausibly-long transcript tokens={count}"
    if count < 10:
        return ""
    from collections import Counter
    counts = Counter(normalized_tokens)
    unique_ratio = len(counts) / max(1, count)
    top_two_ratio = sum(v for _, v in counts.most_common(2)) / max(1, count)
    dominant_ratio = counts.most_common(1)[0][1] / max(1, count)
    if unique_ratio <= 0.25 and top_two_ratio >= 0.82:
        return f"low-diversity repetition unique_ratio={unique_ratio:.3f} top2={top_two_ratio:.3f}"
    if count >= 16 and dominant_ratio >= 0.55:
        return f"dominant-token repetition dominant={dominant_ratio:.3f}"
    for n in (2, 3):
        if count < n * 4:
            continue
        grams = [tuple(normalized_tokens[i:i+n]) for i in range(count - n + 1)]
        gram_counts = Counter(grams)
        most = gram_counts.most_common(1)[0][1]
        if most >= 4 and (most * n) / count >= 0.65:
            return f"repeated-{n}gram count={most}"
    return ""


def _assistant_command_needs_continuation(text: str) -> bool:
    raw = str(text or "").strip().lower()
    value = re.sub(r"[?.!,;:]+$", "", raw).strip()
    if not value:
        return False
    exact_incomplete = {
        "do you know", "do you know about", "do you know where", "do you know who", "do you know what",
        "what is", "what's", "who is", "where is", "when is", "why is",
        "tell me about", "can you tell me", "can you tell me about",
        "have you heard of", "what do you know about",
    }
    if value in exact_incomplete:
        return True
    # A recognizer-finalized sentence/question is complete. Do not open another
    # microphone window merely because its final lexical word is "from"/"in".
    if raw.endswith(("?", ".", "!")):
        return False
    words = value.split()
    if len(words) <= 5 and words[-1] in {
        "about", "of", "in", "at", "from", "with", "for", "to", "the", "a", "an"
    }:
        return True
    return False


def _assistant_collect_command(
    slot: dict[str, Any],
    first_text: str,
    stop_event: threading.Event,
    asr_hints: str = "",
    robot_id: str | None = None,
) -> str:
    command = str(first_text or "").strip()
    if not command or not _assistant_command_needs_continuation(command) or stop_event.is_set():
        return command
    # Alpha Mini ASR can prematurely finalize a short clause such as
    # "Do you know?". Open one short follow-up window and join the next phrase.
    if stop_event.wait(0.12):
        return command
    try:
        continuation = _assistant_command_asr(slot, 3000, robot_id=robot_id)
    except RobotConnectionLost:
        raise
    except Exception as exc:
        log.info("Assistant continuation ASR skipped: %s", exc)
        return command
    continuation = str(continuation or "").strip()
    if not continuation:
        return command
    left = re.sub(r"[?.!,;:]+$", "", command).strip()
    merged = f"{left} {continuation}".strip()
    log.info("Assistant command continuation first=%r next=%r merged=%r", command, continuation, merged)
    return merged


def _assistant_wait_for_question(
    slot: dict[str, Any],
    robot_id: str,
    stop_event: threading.Event,
    *,
    follow_up: bool = False,
) -> str:
    """Wait indefinitely for the first question and briefly for follow-ups."""
    deadline = time.monotonic() + ASSISTANT_FOLLOW_UP_SECONDS if follow_up else None
    while not stop_event.is_set():
        window_ms = _assistant_window_ms(robot_id)
        if deadline is not None:
            remaining_ms = int((deadline - time.monotonic()) * 1000)
            if remaining_ms < 2500:
                return ""
            window_ms = min(window_ms, remaining_ms)
        _assistant_update(
            robot_id, phase="listening_command",
            capture_mode="continuous", follow_up_listening=follow_up, last_error=None,
        )
        text = _assistant_command_asr(slot, window_ms, robot_id=robot_id)
        if stop_event.is_set():
            return ""
        text = str(text or "").strip()
        if text:
            return text
        # No voice yet, or Whisper rejected an ambiguous clip: keep waiting.
        # Avoid hot-looping if the SDK ever returns an empty clip instantly.
        if stop_event.wait(0.08):
            return ""
    return ""


def _assistant_hold_transcript(robot_id: str, text: str, reason: str) -> None:
    _assistant_update(
        robot_id, phase="needs_review", last_user_text=text, transcript_pending=text,
        asr_review_reason=reason, asr_retrying=False, last_error=None,
    )


def _assistant_wait_for_review_resolution(robot_id: str, stop_event: threading.Event) -> bool:
    """Keep the voice session alive while a doubtful transcript is edited.

    Only an explicit Chat submission clears transcript_pending. Wait for its
    session lock before rearming the microphone; never record over Chat TTS.
    """
    while not stop_event.is_set():
        state = _assistant_status(robot_id)
        if not state.get("transcript_pending"):
            e = _education_session(robot_id)
            with e.lock:
                pass
            return not stop_event.wait(0.75)
        if stop_event.wait(0.25):
            break
    return False


def _assistant_loop(
    robot_id: str, stop_event: threading.Event, *, start_without_wake: bool = False,
) -> None:
    phase = "listening_command" if start_without_wake else "waiting_wake"
    _assistant_update(robot_id, running=True, phase=phase, last_error=None)
    startup_stagger_done = False
    follow_up = False
    # Once Hello Mini is heard, the conversation stays active until Stop.
    conversation_active = bool(start_without_wake)
    practice_active = False
    retry_draft = None
    try:
        while not stop_event.is_set():
            slot = _slot_for_robot(robot_id)
            if slot is None:
                follow_up = False
                practice_active = False
                _assistant_update(robot_id, phase="waiting_robot", last_error="Robot chưa kết nối qua LAN SDK")
                if start_without_wake or stop_event.wait(1.0):
                    break
                continue
            if not startup_stagger_done:
                try:
                    worker_offset = max(0, int(slot.get("port") or ALPHA_WORKER_POOL_START_PORT) - ALPHA_WORKER_POOL_START_PORT)
                except (TypeError, ValueError):
                    worker_offset = 0
                stagger_seconds = min(3.75, worker_offset * 0.25)
                startup_stagger_done = True
                if stagger_seconds and stop_event.wait(stagger_seconds):
                    break
            following_up = conversation_active
            follow_up = False
            if not conversation_active:
                with _assistant_config_lock:
                    wake_word = str(_assistant_config.get("wake_word") or "hello mini").strip()
                    wake_mode = "strict_phrase"
                    wake_ms = max(2500, min(int(_assistant_config.get("wake_window_ms") or 3000), 15000))
                _assistant_update(
                    robot_id, phase="waiting_wake", wake_word=wake_word,
                    wake_mode=wake_mode, capture_mode="continuous",
                    listening_until_wake=True, follow_up_listening=False, last_error=None,
                )
                try:
                    heard = _assistant_command_asr(slot, min(wake_ms, 15000), robot_id=robot_id, wake=True)
                except RobotConnectionLost as exc:
                    if stop_event.is_set():
                        break
                    _mark_robot_connection_lost(robot_id, str(exc))
                    _assistant_update(robot_id, phase="waiting_robot", last_error=str(exc))
                    if stop_event.wait(1.0):
                        break
                    continue
                except Exception as exc:
                    # Operator clicked "Dừng nghe": a cancelled in-flight SDK/ASR
                    # operation is not a failed listening attempt.
                    if stop_event.is_set():
                        break
                    _assistant_update(robot_id, phase="error", last_error=str(exc))
                    break
                if stop_event.is_set():
                    break
                if not heard:
                    # A quiet chunk is NOT a timeout. Keep sampling until the
                    # wake phrase or the operator's explicit Stop action.
                    if stop_event.wait(0.08):
                        break
                    continue
                wake_source = _assistant_wake_source_from_heard(heard, wake_word, "strict_phrase")
                log.info(
                    "Assistant wake ASR robot=%s heard=%r wake=%r accepted=%s",
                    robot_id, "[redacted]", wake_word, bool(wake_source),
                )
                if wake_source is None:
                    # Wake detector heard normal ambient speech; ignore it completely.
                    # The assistant is not activated until the configured wake phrase is recognised.
                    continue
                _assistant_update(
                    robot_id,
                    phase="wake_ack",
                    last_heard=heard,
                    last_user_text="",
                    last_reply="",
                    last_error=None,
                    asr_diagnostics={},
                    wake_source=wake_source,
                )
                if not _assistant_play_wake_ack(slot, stop_event):
                    if not stop_event.is_set():
                        _assistant_update(robot_id, last_error="Đã nhận Hello Mini nhưng chưa xác nhận robot đọc xong. Hãy kiểm tra loa và bật nghe lại.")
                    break
                conversation_active = True
                _assistant_update(robot_id, conversation_active=True, listening_until_wake=False)

            # Capture the question separately from wake acknowledgement and TTS.
            _assistant_update(
                robot_id, phase="listening_command", last_error=None,
                capture_mode="continuous", listening_until_wake=False,
                follow_up_listening=following_up, conversation_active=conversation_active,
                voice_mode="conversation" if conversation_active else "wake",
                turn_started_at=time.time(), last_qa_seconds=None,
                last_tts_seconds=None, last_tts_status=None,
            )
            log.info("Assistant command ASR bias robot=%s hints=%r", robot_id, ALPHA_MINI_COMMAND_ASR_HINTS)
            try:
                command = _assistant_wait_for_question(
                    slot, robot_id, stop_event, follow_up=False)
            except RobotConnectionLost as exc:
                if stop_event.is_set():
                    break
                _mark_robot_connection_lost(robot_id, str(exc))
                _assistant_update(robot_id, phase="waiting_robot", last_error=str(exc))
                if stop_event.wait(1.0):
                    break
                continue
            except Exception as exc:
                # Operator clicked "Dừng nghe": a cancelled in-flight SDK/ASR
                # operation is not a failed listening attempt.
                if stop_event.is_set():
                    break
                _assistant_update(robot_id, phase="error", last_error=str(exc))
                break
            command = str(command or "").strip()
            raw_command = command
            command, stripped_echo = _assistant_strip_wake_ack_echo(command)
            if stripped_echo:
                log.warning(
                    "Stripped wake acknowledgement echo robot=%s echo=%r raw=%r cleaned=%r",
                    robot_id, "[redacted]", "[redacted]", "[redacted]",
                )
            log.info("Assistant command ASR robot=%s chars=%d", robot_id, len(command))
            if command and not stop_event.is_set():
                try:
                    command = _assistant_collect_command(
                        slot, command, stop_event, ALPHA_MINI_COMMAND_ASR_HINTS, robot_id=robot_id
                    )
                except RobotConnectionLost as exc:
                    _mark_robot_connection_lost(robot_id, str(exc))
                    _assistant_update(robot_id, phase="waiting_robot", last_error=str(exc))
                    if stop_event.wait(1.0):
                        break
                    continue
            if stop_event.is_set():
                break
            if not command:
                if retry_draft is not None:
                    _assistant_hold_transcript(robot_id, *retry_draft)
                    retry_draft = None
                    if _assistant_wait_for_review_resolution(robot_id, stop_event):
                        continue
                    break
                if stop_event.is_set():
                    break
                # Silence is never a session-ending event after wake activation.
                _assistant_update(robot_id, phase="listening_command" if conversation_active else "waiting_wake", follow_up_listening=conversation_active, last_error=None)
                continue
            quality_reason = _assistant_low_quality_asr_reason(command)
            repetition_reason = _assistant_pathological_asr_reason(command)
            if quality_reason or repetition_reason:
                reject_reason = quality_reason or repetition_reason
                log.warning(
                    "Rejected pathological command ASR robot=%s reason=%s text=%r",
                    robot_id, reject_reason, "[redacted]",
                )
                if retry_draft is not None:
                    _assistant_hold_transcript(robot_id, *retry_draft)
                    retry_draft = None
                    if _assistant_wait_for_review_resolution(robot_id, stop_event):
                        continue
                    break
                _assistant_update(
                    robot_id,
                    phase="listening_command" if conversation_active else "waiting_wake",
                    last_heard="",
                    last_user_text="",
                    last_error=None,
                )
                follow_up = conversation_active
                continue

            review_reason = _assistant_asr_review_reason(robot_id, command, practice_active=practice_active)
            if review_reason:
                # A noisy Vietnamese clip must not silently become a KB query.
                if start_without_wake and retry_draft is None:
                    _assistant_update(robot_id, phase="speaking", asr_retrying=True)
                    try:
                        delivery = speak_education_answer_delivery(
                            slot, "Mình chưa nghe rõ. Bạn nói lại nhé.", stop_event,
                        )
                    except Exception:
                        log.warning("Robot could not deliver the speech retry prompt", exc_info=True)
                        delivery = "completion_unconfirmed"
                    if stop_event.is_set():
                        break
                    if delivery == "sdk_ack_confirmed":
                        if stop_event.wait(0.35):
                            break
                        retry_draft = (command, review_reason)
                        follow_up = True
                        continue
                    # Preserve the editable transcript, but do not rearm ASR
                    # after a retry prompt whose playback is unconfirmed.
                    _assistant_hold_transcript(robot_id, command, review_reason)
                    _assistant_update(robot_id, last_tts_status=delivery,
                                      last_error="Chưa xác nhận robot đọc xong. Bạn có thể sửa câu vừa nhận và gửi trong chat.")
                    break
                _assistant_hold_transcript(robot_id, command, review_reason)
                if _assistant_wait_for_review_resolution(robot_id, stop_event):
                    continue
                break
            retry_draft = None
            _assistant_update(robot_id, phase="thinking", last_user_text=command,
                              asr_retrying=False, last_error=None)
            try:
                e = _education_session(robot_id)
                qa_start=time.monotonic()
                with e.lock:
                    result = e.ask(command)
                tutor_mode = (result.get("coverage") or {}).get("tutor_mode")
                if result.get("route") != "local_tutor_conversation":
                    practice_active = False
                elif tutor_mode != "social":
                    practice_active = tutor_mode == "practice"
                _assistant_update(robot_id,last_qa_seconds=round(time.monotonic()-qa_start,2))
                reply = result["answer_text"]
                tts_reply = result["spoken_text"]
                meta = {"response_id": result.get("message_id"), "model": "Core QA",
                        "provider": "education", "provider_label": "KB + RAG + LLM"}
                _assistant_update(robot_id, education_session_id=e.sid,
                                  education_message_id=result.get("message_id"),last_spoken_text=result["spoken_text"],spoken_telemetry=result.get("spoken_telemetry"))
            except Exception as exc:
                _assistant_update(robot_id, phase="error", last_error=str(exc))
                if stop_event.wait(1.0):
                    break
                continue
            if stop_event.is_set():
                break
            from src.audio_transcripts.listening_tools import checked_descriptor
            playback=checked_descriptor(result.get("audio_playback")) if result.get("route")=="listening_mcp_playback" else None
            if playback:
                from .listening_media import play_sync
                _assistant_update(robot_id,phase="speaking",last_reply=reply,last_tts_status="pending",last_spoken_text="")
                started=time.monotonic()
                delivery=play_sync(robot_id,slot,playback["track_id"],worker_request_at,stop_event)
                _assistant_update(robot_id,last_tts_status="delivery_unconfirmed" if delivery.get("fetched") else "completion_unconfirmed",last_tts_seconds=round(time.monotonic()-started,2),phase="waiting_wake")
                with _assistant_sessions_lock:
                    session=_assistant_session(robot_id);session["turn_count"]=int(session.get("turn_count") or 0)+1
                if not delivery.get("fetched") or stop_event.is_set():break
                continue
            # Robot TTS is more reliable when the whole answer is sent as one flat utterance.
            # Preserve display formatting in `reply`, but remove newlines/repeated whitespace for speech.
            tts_reply = re.sub(r"\s+", " ", str(tts_reply or "")).strip()
            if not tts_reply:
                # Full grammar, model sentences and prose remain visible.
                # No empty or non-vocabulary utterance reaches the SDK.
                follow_up = conversation_active
                _assistant_update(robot_id, phase="listening_command" if follow_up else "waiting_wake", last_reply=reply,
                                  last_error=None, last_tts_status="display_only",
                                  last_tts_seconds=0, speech_wait_seconds=0)
                education.record_speech_status(result.get("session_id"), result.get("message_id"), "display_only")
                with _assistant_sessions_lock:
                    session = _assistant_session(robot_id)
                    session["turn_count"] = int(session.get("turn_count") or 0) + 1
                    session["last_response_id"] = meta.get("response_id")
                    session["updated_at"] = time.time()
                continue
            # Keep the recorder closed until every spoken chunk is acknowledged.
            _assistant_update(robot_id, phase="speaking", last_reply=reply,
                              last_error=None, last_tts_status="pending",
                              speech_wait_seconds=round(_assistant_tts_wait_seconds(tts_reply), 2))
            try:
                tts_start=time.monotonic()
                delivery = speak_education_answer_with_plan(slot, tts_reply, stop_event,result.get("spoken_telemetry"))
                confirmed = delivery == "sdk_ack_confirmed"
                _assistant_update(robot_id,last_tts_seconds=round(time.monotonic()-tts_start,2),
                                  last_tts_status=delivery)
                education.record_speech_status(result.get("session_id"), result.get("message_id"), delivery)
            except Exception as exc:
                education.record_speech_status(result.get("session_id"), result.get("message_id"), "error")
                _assistant_update(robot_id, phase="error", last_error="Đã có câu trả lời nhưng robot chưa xác nhận đọc xong. Hãy kiểm tra loa và bật nghe lại.")
                # No confirmed completion means the speaker may still be
                # active. Do not reopen the microphone or replay the utterance.
                break

            with _assistant_sessions_lock:
                session = _assistant_session(robot_id)
                # Chat history belongs exclusively to the Core SQLite store.
                session["history"] = []
                session["turn_count"] = int(session.get("turn_count") or 0) + 1
                session["last_response_id"] = meta.get("response_id")
                session["model"] = meta.get("model")
                session["provider"] = meta.get("provider")
                session["provider_label"] = meta.get("provider_label")
                session["updated_at"] = time.time()

            # Reliable TTS runs in ACK mode; on this SDK the ACK arrives only after
            # playback completes. Poll the worker's command sequence so ASR cannot
            # restart and call stop_tts() while Mini is still speaking.
            # Preserve a short settle interval after SDK playback ACK; the
            # robot microphone must not re-open while the speaker is fading out.
            if confirmed and stop_event.wait(0.35):
                break
            if not confirmed:
                if not stop_event.is_set():
                    _assistant_update(robot_id, last_error="Chưa xác nhận robot đọc xong; nội dung đã lưu trong chat. Hãy kiểm tra loa và bật nghe lại.")
                # A no-ACK transport dispatch does not prove the speaker
                # stopped. Never rearm the microphone on an estimate alone.
                break
            # A tutor goodbye ends only the lesson topic, not the voice session.
            follow_up = conversation_active
    finally:
        _assistant_update(robot_id, running=False, phase="idle", follow_up_listening=False,
                          conversation_active=False, asr_retrying=False)
        with _assistant_sessions_lock:
            _assistant_threads.pop(robot_id, None)
            _assistant_stop_events.pop(robot_id, None)






def _assistant_empty_speech_message(robot_id: str) -> str:
    diagnostics = _assistant_status(robot_id).get("asr_diagnostics") or {}
    reason = str(diagnostics.get("rejected_reason") or "").lower()
    if "energy floor" in reason or "no human speech" in reason:
        return "Đã thu âm nhưng chưa phát hiện giọng nói rõ. Hãy nói gần micro khi đang nghe."
    if "transcript exceeds detected speech duration" in reason:
        return ("Micro robot nghe được âm thanh nền hoặc lời nói chưa đủ rõ. "
                "Hãy nói gần Alpha Mini và tạm dừng video/âm thanh đang phát trên máy tính.")
    if diagnostics.get("audio_bytes"):
        return "Whisper đã nhận audio nhưng chưa nhận dạng được câu hỏi. Hãy nói rõ và thử lại."
    return "Chưa nhận được câu nói. Hãy thử lại khi robot đang nghe."


def _assistant_window_ms(robot_id: str) -> int:
    value = _assistant_status(robot_id).get("command_window_ms")
    return value if value in {3000,5000,8000,12000} else 12000


def _assistant_asr_review_reason(robot_id: str, text: str, *, practice_active: bool = False) -> str:
    """Never reinterpret uncertain Vietnamese speech as a different question.

    A plausible-looking Whisper hallucination can pass VAD and still be unrelated
    to an English lesson. Hold those turns for human correction, retaining the
    exact raw transcript; do not invent an ASR correction or call the Core.
    """
    raw = str(text or "").strip()
    if not raw:
        return ""
    diagnostics = _assistant_status(robot_id).get("asr_diagnostics") or {}
    from .spoken_numbers import has_incomplete_number_reference
    if has_incomplete_number_reference(raw):
        return "ASR missing number after textbook label: verify transcript"
    if diagnostics.get("capture_phase") == "question":
        end_gap = diagnostics.get("vad_end_gap_ms")
        if type(end_gap) in (int, float) and end_gap < 100:
            return "ASR speech reached recording boundary: verify transcript"
        if diagnostics.get("mixed_candidate") == "lexical_slot_needs_review":
            return "ASR cannot confirm the English word: verify transcript"
        if diagnostics.get("mixed_candidate"):
            return "ASR selected a mixed-language alternative: verify transcript"
        from .mixed_asr_candidates import localized_lexical_target, missing_lexical_target, uncertain_lexical_scaffold
        if diagnostics.get("requested_language") == "auto" and (localized_lexical_target(raw) or missing_lexical_target(raw) or uncertain_lexical_scaffold(raw)):
            return "ASR cannot confirm the English word: verify transcript"
        logprob = diagnostics.get("mean_segment_logprob")
        if type(logprob) in {float, int} and logprob < -0.65:
            return "ASR confidence low: verify transcript"
    folded = "".join(c for c in unicodedata.normalize("NFD", raw.lower())
                     if unicodedata.category(c) != "Mn").replace("đ", "d")
    # Short English questions without Vietnamese accents are not changed.
    vietnamese = ("đ" in raw.lower() or any(unicodedata.category(c) == "Mn"
                  for c in unicodedata.normalize("NFD", raw)))
    if not vietnamese:
        return ""
    educational = re.search(
        r"\b(?:unit|lop|tu vung|nghia|phat am|ngu phap|tieng anh|mau cau|"
        r"bai hoc|bai doc|sach|trang|chu cai|chu de|vi du|hoi thoai|"
        r"tu [a-z]{2,30} nghia)\b", folded,
    )
    if not educational and (len(folded.split()) >= 5 or
                            re.match(r"^(?:lay|cho|doc|liet ke|tim)\b", folded)):
        from src.web.chat_tutor_conversation_v1 import intent, open_dialogue_candidate
        # Only high-confidence contextual personal dialogue may continue.
        # Unrelated or noisy Vietnamese still goes to the editable draft.
        if (intent(raw, practice_active=practice_active) is None
                and not (practice_active and open_dialogue_candidate(raw, contextual=True))):
            return "ASR transcript has no clear lesson target: verify transcript"
    return ""


def _assistant_single_turn(robot_id: str, stop_event: threading.Event) -> None:
    """One operator-initiated recording, then the same Core QA and TTS."""
    _assistant_update(
        robot_id, running=True, phase="listening_command",
        capture_mode="continuous", last_error=None,
        asr_diagnostics={}, turn_started_at=time.time()
    )
    try:
        slot=_slot_for_robot(robot_id)
        if slot is None:
            raise RuntimeError("Robot chưa kết nối qua LAN SDK")
        if stop_event.is_set():return
        # Direct Listen is also voice-activated; it does not expire merely
        # because the student took longer than three seconds to begin.
        command=_assistant_wait_for_question(slot,robot_id,stop_event)
        if stop_event.is_set():return
        command=str(command or "").strip()
        if not command:
            return
        if _assistant_command_needs_continuation(command):
            command=_assistant_collect_command(slot,command,stop_event,robot_id=robot_id)
        if stop_event.is_set():return
        reason=_assistant_low_quality_asr_reason(command) or _assistant_pathological_asr_reason(command)
        if reason:
            raise RuntimeError("Giọng nói chưa đủ rõ. Hãy thử lại.")
        review_reason = _assistant_asr_review_reason(robot_id, command)
        if _assistant_status(robot_id).get("review_transcript") or review_reason:
            _assistant_update(robot_id, transcript_pending=command,last_user_text=command,
                              asr_review_reason=review_reason,last_error=None)
            return
        _assistant_update(robot_id,phase="thinking",last_user_text=command,last_error=None)
        e=_education_session(robot_id)
        qa_start=time.monotonic()
        with e.lock:
            if stop_event.is_set():return
            result=e.ask(command)
        _assistant_update(robot_id,last_qa_seconds=round(time.monotonic()-qa_start,2))
        if stop_event.is_set():return
        from src.audio_transcripts.listening_tools import checked_descriptor
        playback=checked_descriptor(result.get("audio_playback")) if result.get("route")=="listening_mcp_playback" else None
        if playback:
            from .listening_media import play_sync
            _assistant_update(robot_id,phase="speaking",last_reply=result["answer_text"],education_session_id=e.sid,education_message_id=result.get("message_id"),last_spoken_text="",last_tts_status="pending")
            started=time.monotonic()
            delivery=play_sync(robot_id,slot,playback["track_id"],worker_request_at,stop_event)
            _assistant_update(robot_id,phase="idle",last_tts_status="delivery_unconfirmed" if delivery.get("fetched") else "completion_unconfirmed",last_tts_seconds=round(time.monotonic()-started,2))
            with _assistant_sessions_lock:
                session=_assistant_session(robot_id);session["turn_count"]=int(session.get("turn_count") or 0)+1
            return
        if not result["spoken_text"]:
            _assistant_update(
                robot_id, phase="idle", last_reply=result["answer_text"],
                education_session_id=e.sid,
                education_message_id=result.get("message_id"),
                last_spoken_text="", spoken_telemetry=result.get("spoken_telemetry"),
                last_tts_status="display_only", last_tts_seconds=0,
            )
            education.record_speech_status(result.get("session_id"), result.get("message_id"), "display_only")
            with _assistant_sessions_lock:
                session=_assistant_session(robot_id)
                session["turn_count"]=int(session.get("turn_count") or 0)+1
            return
        _assistant_update(robot_id,phase="speaking",last_reply=result["answer_text"],
                          education_session_id=e.sid,education_message_id=result.get("message_id"),last_spoken_text=result["spoken_text"],spoken_telemetry=result.get("spoken_telemetry"))
        tts_start=time.monotonic()
        try:
            delivery=speak_education_answer_with_plan(slot,result["spoken_text"],stop_event,result.get("spoken_telemetry"))
        except Exception:
            education.record_speech_status(result.get("session_id"), result.get("message_id"), "error")
            _assistant_update(robot_id,last_tts_status="error")
            raise
        _assistant_update(robot_id,last_tts_seconds=round(time.monotonic()-tts_start,2),
                          last_tts_status=delivery)
        education.record_speech_status(result.get("session_id"), result.get("message_id"), delivery)
        if delivery not in ("sdk_ack_confirmed", "delivery_unconfirmed") and not stop_event.is_set():
            raise RuntimeError("Đã có đáp án nhưng SDK chưa xác nhận TTS.")
        with _assistant_sessions_lock:
            session=_assistant_session(robot_id)
            session["turn_count"]=int(session.get("turn_count") or 0)+1
    except Exception as exc:
        if not stop_event.is_set():
            _assistant_update(robot_id,last_error=str(exc))
    finally:
        _assistant_update(robot_id,running=False,phase="idle")
        with _assistant_sessions_lock:
            _assistant_threads.pop(robot_id,None)
            _assistant_stop_events.pop(robot_id,None)


def _assistant_start(
    robot_id: str, *, direct: bool = False, start_without_wake: bool = False,
    language: str = "auto", review: bool = False, listen_seconds: int = 12,
) -> dict[str, Any]:
    e = _education_session(robot_id)
    with e.lock:
        return _assistant_start_education(
            robot_id, direct=direct, start_without_wake=start_without_wake,
            language=language, review=review, listen_seconds=listen_seconds,
        )

def prepare_robot_asr(robot_id: str) -> None:
    """Ready the decoder for a connected robot without starting capture."""
    global ALPHA_MULTILINGUAL_ASR_ENABLED
    if _slot_for_robot(robot_id) is None:
        raise RuntimeError("Robot chưa kết nối qua LAN SDK")
    with _state_lock:
        robot = robots.get(robot_id) or {}
        address = str(robot.get("address") or robot.get("ip") or "")
    if not address:
        raise RuntimeError("Robot chưa có địa chỉ LAN để nhận âm thanh.")
    from .voice_runtime import ensure_voice_asr
    health = ensure_voice_asr(address)
    if health.get("model") != "small" or not health.get("ok"):
        raise RuntimeError("Whisper Small chưa sẵn sàng để nhận giọng nói.")
    ALPHA_MULTILINGUAL_ASR_ENABLED = True


def _assistant_start_education(
    robot_id: str, *, direct: bool = False, start_without_wake: bool = False,
    language: str = "auto", review: bool = False, listen_seconds: int = 12,
) -> dict[str, Any]:
    if listen_seconds not in {3,5,8,12}:
        raise ValueError("Thời gian nghe không hợp lệ")
    if language not in {"auto", "vi", "en"}:
        raise ValueError("Ngôn ngữ nhận dạng không hợp lệ.")
    if review and not direct:
        raise ValueError("Kiểm tra văn bản trước khi gửi chỉ dùng cho Nói ngay")
    if direct and start_without_wake:
        raise ValueError("Chọn nghe một lượt hoặc trò chuyện liên tục")
    prepare_robot_asr(robot_id)
    with _assistant_sessions_lock:
        existing = _assistant_threads.get(robot_id)
        if existing and existing.is_alive():
            return _assistant_status(robot_id)
        stop_event = threading.Event()
        thread = threading.Thread(
            target=_assistant_single_turn if direct else _assistant_loop,
            args=(robot_id, stop_event),
            kwargs={"start_without_wake": True} if start_without_wake else {},
            daemon=True,
            name=f"mini-ai-{robot_id[:8]}",
        )
        _assistant_stop_events[robot_id] = stop_event
        _assistant_threads[robot_id] = thread
        _assistant_update(
            robot_id,
            running=True,
            phase="starting",
            last_heard="",
            last_user_text="",
            last_reply="",
            last_error=None,
            asr_diagnostics={},
            last_spoken_text="",
            asr_language=language,
            review_transcript=bool(review),
            transcript_pending="",
            asr_review_reason="",
            asr_retrying=False,
            command_window_ms=listen_seconds*1000,
            capture_started_at=None,
            capture_window_ms=0,
            capture_kind="",
            capture_mode="continuous",
            listening_until_wake=not (direct or start_without_wake),
            conversation_active=bool(start_without_wake),
            last_qa_seconds=None,
            last_tts_seconds=None,
            turn_started_at=None,
            voice_mode="direct" if direct else "conversation" if start_without_wake else "wake",
            last_tts_status=None,
        )
        thread.start()
    return _assistant_status(robot_id)


def _assistant_stop(robot_id: str, *, wait: bool = True) -> dict[str, Any]:
    with _assistant_sessions_lock:
        stop_event = _assistant_stop_events.get(robot_id)
        thread = _assistant_threads.get(robot_id)
        phase = (_assistant_sessions.get(robot_id) or {}).get("phase")
        first_stop = stop_event is not None and not stop_event.is_set()
        if first_stop:
            stop_event.set()
    endpoint = None
    if phase in {"speaking", "wake_ack"} and (first_stop or stop_event is None):
        endpoint = "/api/stop-tts"
    elif first_stop and phase in {"waiting_wake", "listening_command"}:
        endpoint = "/api/speech/stop"
    if endpoint:
        slot = _slot_for_robot(robot_id, verify=False)
        if slot is not None:
            try:
                worker_request_at(slot["base_url"], endpoint, method="POST", payload={}, timeout=4)
            except Exception:
                log.debug("Could not stop robot audio on %s", endpoint, exc_info=True)
    if wait and thread and thread.is_alive() and thread is not threading.current_thread():
        thread.join(timeout=3.0)
    if not thread or not thread.is_alive():
        _assistant_update(robot_id, running=False, phase="idle")
    else:
        _assistant_update(robot_id, phase="stopping")
    return _assistant_status(robot_id)


def disconnect_robot(robot_id: str) -> bool:
    _assistant_stop(robot_id, wait=False)
    with _state_lock:
        remembered = dict(robots.get(robot_id) or {})
    if remembered:
        _remember_robot(remembered, desired_connected=False)
    slot = _slot_for_robot(robot_id)
    if slot is None:
        with _state_lock:
            if robot_id in robots:
                robots[robot_id]["connected"] = False
                robots[robot_id]["status"] = "discovered"
                robots[robot_id]["health_state"] = "DISCOVERED"
                robots[robot_id]["desired_connected"] = False
                robots[robot_id]["reconnect_attempts"] = 0
                robots[robot_id]["next_reconnect_at"] = 0.0
        _publish_event("robots")
        return True
    try:
        worker_request_at(slot["base_url"], "/api/release", method="POST", payload={}, timeout=8)
        ok = True
    except Exception as exc:
        log.warning("Worker release failed robot=%s port=%s: %s", robot_id, slot.get("port"), exc)
        ok = False
    with _worker_pool_lock:
        slot["robot_id"] = None
        slot["address"] = None
        slot["reserved"] = False
    with _state_lock:
        if robot_id in robots:
            robots[robot_id]["connected"] = False
            robots[robot_id]["status"] = "discovered"
            robots[robot_id]["health_state"] = "DISCOVERED"
            robots[robot_id]["desired_connected"] = False
            robots[robot_id]["reconnect_attempts"] = 0
            robots[robot_id]["next_reconnect_at"] = 0.0
            robots[robot_id].pop("worker_port", None)
    _sync_robot_connection_flags()
    set_state(is_connected=any(r.get("connected") for r in robots.values()), error=None if ok else "Worker release failed")
    _publish_event("robots")
    return ok


def _fleet_action_queue_snapshot() -> dict[str, Any]:
    """Return the authoritative shared action queue used by the whole fleet."""
    with _fleet_action_queue.mutex:
        pending_raw = list(_fleet_action_queue.queue)
    with _fleet_action_lock:
        current = dict(_fleet_action_current) if _fleet_action_current else None
        generation = _fleet_action_generation
        history = [dict(item) for item in _fleet_action_history[-10:]]
        paused = bool(_fleet_action_paused)
    pending = [{
        "sequence": item.get("sequence"),
        "action_name": item.get("action_name"),
        "robot_ids": list(item.get("robot_ids") or []),
        "enqueued_at": item.get("enqueued_at"),
        "sync_id": item.get("sync_id"),
        "status": "pending",
    } for item in pending_raw]
    return {
        "mode": "shared_fifo_barrier",
        "generation": generation,
        "paused": paused,
        "running": current,
        "pending": pending,
        "pending_count": len(pending),
        "total_count": len(pending) + (1 if current else 0),
        "history": history,
    }


def _persist_fleet_action_queue() -> None:
    try:
        with _fleet_action_persist_lock:
            with _fleet_action_queue.mutex:
                pending = [dict(item) for item in list(_fleet_action_queue.queue)]
            with _fleet_action_lock:
                current = dict(_fleet_action_current) if _fleet_action_current else None
                history = [dict(item) for item in _fleet_action_history[-20:]]
                sequence = int(_fleet_action_sequence)
                paused = bool(_fleet_action_paused)
            QUEUE_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "schema": 1,
                "saved_at": time.time(),
                "sequence": sequence,
                "paused": paused,
                "pending": pending,
                "current": current,
                "history": history,
            }
            tmp = QUEUE_STATE_PATH.with_name(
                f"{QUEUE_STATE_PATH.name}.{os.getpid()}.{threading.get_ident()}.tmp"
            )
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, QUEUE_STATE_PATH)
    except Exception as exc:
        log.warning("Could not persist fleet action queue: %s", exc)

def _restore_fleet_action_queue() -> None:
    global _fleet_action_sequence, _fleet_action_paused
    if not QUEUE_STATE_PATH.is_file():
        return
    try:
        payload = json.loads(QUEUE_STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            return
        pending = payload.get("pending") or []
        restored_history = payload.get("history") or []
        previous_current = payload.get("current") if isinstance(payload.get("current"), dict) else None
        max_sequence = int(payload.get("sequence", 0) or 0)
        with _fleet_action_lock:
            _fleet_action_history[:] = [dict(x) for x in restored_history if isinstance(x, dict)][-20:]
            if previous_current:
                interrupted = {
                    "sequence": previous_current.get("sequence"),
                    "action_name": previous_current.get("action_name"),
                    "sync_id": previous_current.get("sync_id"),
                    "robot_ids": list(previous_current.get("robot_ids") or []),
                    "status": "interrupted_restart",
                    "failures": {},
                    "finished_at": time.time(),
                }
                _fleet_action_history.append(interrupted)
                max_sequence = max(max_sequence, int(previous_current.get("sequence", 0) or 0))
            _fleet_action_sequence = max(_fleet_action_sequence, max_sequence)
            generation = _fleet_action_generation
        restored = 0
        if pending:
            # Pause before exposing restored items to a worker that may already be blocked on queue.get().
            with _fleet_action_pause_condition:
                _fleet_action_paused = True
        for raw in pending:
            if restored >= FLEET_ACTION_QUEUE_MAX or not isinstance(raw, dict):
                break
            action_name = str(raw.get("action_name") or "").strip()[:160]
            robot_ids = [str(x) for x in (raw.get("robot_ids") or []) if str(x)]
            if not action_name or not robot_ids:
                continue
            item = {
                "sequence": int(raw.get("sequence", 0) or 0),
                "action_name": action_name,
                "robot_ids": list(dict.fromkeys(robot_ids)),
                "enqueued_at": float(raw.get("enqueued_at", 0) or time.time()),
                "generation": generation,
                "sync_id": str(raw.get("sync_id") or uuid.uuid4()),
                "restored_after_restart": True,
            }
            _fleet_action_sequence = max(_fleet_action_sequence, int(item["sequence"]))
            _fleet_action_queue.put_nowait(item)
            restored += 1
        if restored:
            # Safety invariant: persisted work never auto-runs immediately after a process restart.
            # The operator must explicitly Resume once robot sessions are healthy again.
            with _fleet_action_pause_condition:
                _fleet_action_paused = True
        log.info("Restored %s pending fleet actions; previous running action was not replayed; paused=%s", restored, _fleet_action_paused)
        _persist_fleet_action_queue()
    except Exception as exc:
        log.warning("Could not restore fleet action queue: %s", exc)


def _set_fleet_action_paused(paused: bool) -> bool:
    global _fleet_action_paused
    with _fleet_action_pause_condition:
        _fleet_action_paused = bool(paused)
        if not _fleet_action_paused:
            _fleet_action_pause_condition.notify_all()
    _persist_fleet_action_queue()
    _publish_event("queue")
    return _fleet_action_paused

def _remove_pending_fleet_action(sequence: int) -> bool:
    removed = False
    with _fleet_action_queue.mutex:
        items = list(_fleet_action_queue.queue)
        kept = [item for item in items if int(item.get("sequence", 0) or 0) != int(sequence)]
        removed_count = len(items) - len(kept)
        if removed_count:
            _fleet_action_queue.queue.clear()
            _fleet_action_queue.queue.extend(kept)
            _fleet_action_queue.unfinished_tasks = max(0, _fleet_action_queue.unfinished_tasks - removed_count)
            if _fleet_action_queue.unfinished_tasks == 0:
                _fleet_action_queue.all_tasks_done.notify_all()
            _fleet_action_queue.not_full.notify_all()
            removed = True
    if removed:
        _persist_fleet_action_queue()
        _publish_event("queue")
    return removed

def _reorder_pending_fleet_actions(sequence_order: list[int]) -> list[int]:
    requested = [int(x) for x in sequence_order]
    with _fleet_action_queue.mutex:
        items = list(_fleet_action_queue.queue)
        by_sequence = {int(item.get("sequence", 0) or 0): item for item in items}
        ordered = [by_sequence[seq] for seq in requested if seq in by_sequence]
        requested_set = set(requested)
        ordered.extend(item for item in items if int(item.get("sequence", 0) or 0) not in requested_set)
        _fleet_action_queue.queue.clear()
        _fleet_action_queue.queue.extend(ordered)
        result = [int(item.get("sequence", 0) or 0) for item in ordered]
    _persist_fleet_action_queue()
    _publish_event("queue")
    return result


def _cancel_fleet_action_queue() -> int:
    """Invalidate the current shared item and atomically discard all pending items."""
    global _fleet_action_generation
    with _fleet_action_lock:
        _fleet_action_generation += 1
        generation = _fleet_action_generation
        if _fleet_action_current is not None:
            _fleet_action_current["cancel_requested"] = True
            _fleet_action_current["status"] = "stopping"
    with _fleet_action_queue.mutex:
        removed = len(_fleet_action_queue.queue)
        if removed:
            _fleet_action_queue.queue.clear()
            _fleet_action_queue.unfinished_tasks = max(0, _fleet_action_queue.unfinished_tasks - removed)
            if _fleet_action_queue.unfinished_tasks == 0:
                _fleet_action_queue.all_tasks_done.notify_all()
            _fleet_action_queue.not_full.notify_all()
    log.info("Fleet action queue cancelled generation=%s removed=%s", generation, removed)
    _persist_fleet_action_queue()
    _publish_event("queue")
    return removed


def _stop_current_fleet_action() -> tuple[int | None, list[str]]:
    """Return the current shared action sequence/targets without clearing pending work."""
    with _fleet_action_lock:
        if not _fleet_action_current:
            return None, []
        return int(_fleet_action_current.get("sequence") or 0), list(_fleet_action_current.get("robot_ids") or [])


def _mark_current_fleet_action_stopped(sequence: int | None) -> None:
    """Tell the fleet barrier to advance after the current robot action was interrupted."""
    if not sequence:
        return
    with _fleet_action_lock:
        if _fleet_action_current and int(_fleet_action_current.get("sequence") or 0) == int(sequence):
            _fleet_action_current["skip_requested"] = True
            _fleet_action_current["status"] = "stopping"
    _persist_fleet_action_queue()
    _publish_event("queue")


def _enqueue_fleet_action(target_ids: list[str], action_name: str) -> dict[str, Any]:
    global _fleet_action_sequence
    with _state_lock:
        connected_ids = {rid for rid, robot in robots.items() if robot.get("connected")}
    unique_targets = list(dict.fromkeys(str(rid) for rid in target_ids if str(rid) in connected_ids))
    if not unique_targets:
        raise RuntimeError("Không có robot mục tiêu đang kết nối")
    with _fleet_action_lock:
        _fleet_action_sequence += 1
        sequence = _fleet_action_sequence
        generation = _fleet_action_generation
    item = {
        "sequence": sequence,
        "action_name": action_name[:160],
        "robot_ids": unique_targets,
        "enqueued_at": time.time(),
        "generation": generation,
        "sync_id": str(uuid.uuid4()),
    }
    _fleet_action_queue.put_nowait(item)
    _persist_fleet_action_queue()
    _publish_event("queue")
    return dict(item)


def _fleet_action_send_one(rid: str, item: dict[str, Any], execute_at_ms: float) -> dict[str, Any]:
    with _fleet_action_lock:
        if int(item["generation"]) != int(_fleet_action_generation):
            return {"robot_id": rid, "ok": False, "error": "Hàng chờ đã bị hủy trước khi phát lệnh"}
    slot = _slot_for_robot(rid, verify=False)
    if slot is None:
        return {"robot_id": rid, "ok": False, "error": "Robot chưa kết nối"}
    try:
        result = worker_request_at(
            slot["base_url"], "/api/action", method="POST",
            payload={
                "action_name": item["action_name"],
                "sync_id": item["sync_id"],
                "execute_at_ms": execute_at_ms,
            },
            timeout=5,
        )
        return {
            "robot_id": rid,
            "ok": bool(result.get("queued", result.get("ok", False))),
            "worker_port": slot.get("port"),
            "response": result,
        }
    except Exception as exc:
        return {"robot_id": rid, "ok": False, "worker_port": slot.get("port"), "error": str(exc)}


def _fleet_action_wait_barrier(item: dict[str, Any], robot_ids: list[str]) -> tuple[str, dict[str, Any]]:
    """Wait until every successfully dispatched robot reports this sync_id completed."""
    deadline = time.monotonic() + FLEET_ACTION_TIMEOUT
    sync_id = str(item["sync_id"])
    observed = {rid: False for rid in robot_ids}
    failures: dict[str, str] = {}
    while robot_ids:
        with _fleet_action_lock:
            if int(item["generation"]) != int(_fleet_action_generation):
                return "cancelled", failures
            if (
                _fleet_action_current
                and int(_fleet_action_current.get("sequence") or 0) == int(item.get("sequence") or 0)
                and _fleet_action_current.get("skip_requested")
            ):
                return "stopped", failures
        all_done = True
        robot_state: dict[str, Any] = {}
        for rid in robot_ids:
            slot = _slot_for_robot(rid, verify=False)
            if slot is None:
                failures[rid] = "Worker chưa được gán"
                robot_state[rid] = {"status": "failed", "error": failures[rid]}
                continue
            try:
                metrics = worker_request_at(slot["base_url"], "/api/metrics", timeout=2)
                q = metrics.get("action_queue") or {}
                running = q.get("running") or {}
                pending = q.get("pending") or []
                running_match = str(running.get("sync_id") or "") == sync_id
                pending_match = any(str(p.get("sync_id") or "") == sync_id for p in pending)
                last = metrics.get("last_command") or {}
                last_match = str(last.get("sync_id") or "") == sync_id and str(last.get("name") or "") == "action"
                if running_match or pending_match:
                    observed[rid] = True
                    all_done = False
                    robot_state[rid] = {"status": "running" if running_match else "queued", "worker_port": slot.get("port")}
                elif last_match:
                    observed[rid] = True
                    if last.get("error") or last.get("result") is False:
                        failures[rid] = str(last.get("error") or "Robot báo hành động thất bại")
                        robot_state[rid] = {"status": "failed", "error": failures[rid], "worker_port": slot.get("port")}
                    else:
                        robot_state[rid] = {"status": "done", "worker_port": slot.get("port")}
                else:
                    # The command can be between HTTP acknowledgement and the action
                    # worker's first snapshot. Do not advance until this sync_id has
                    # actually been observed on that robot.
                    all_done = False
                    robot_state[rid] = {"status": "dispatching", "worker_port": slot.get("port")}
            except Exception as exc:
                all_done = False
                robot_state[rid] = {"status": "unreachable", "error": str(exc), "worker_port": slot.get("port")}
        queue_changed = False
        with _fleet_action_lock:
            if _fleet_action_current and _fleet_action_current.get("sequence") == item.get("sequence"):
                queue_changed = _fleet_action_current.get("robots") != robot_state
                _fleet_action_current["robots"] = robot_state
        if queue_changed:
            _publish_event("queue")
        if all_done and all(observed.values()):
            return ("failed" if failures else "done"), failures
        if time.monotonic() >= deadline:
            for rid in robot_ids:
                if not observed.get(rid):
                    failures.setdefault(rid, "Timeout chờ robot hoàn tất hành động")
            return "timeout", failures
        time.sleep(FLEET_ACTION_POLL_INTERVAL)
    return "failed", failures


def _fleet_action_worker() -> None:
    global _fleet_action_current
    while True:
        with _fleet_action_pause_condition:
            while _fleet_action_paused:
                _fleet_action_pause_condition.wait(timeout=1.0)
        item = _fleet_action_queue.get()
        requeued = False
        stale_generation = False
        # Re-check Pause after get(): the worker may have been blocked inside queue.get()
        # when another thread paused/restored the queue. Holding the same condition lock
        # while marking current makes Pause vs dispatch an atomic transition.
        with _fleet_action_pause_condition:
            if _fleet_action_paused:
                with _fleet_action_queue.mutex:
                    _fleet_action_queue.queue.appendleft(item)
                    _fleet_action_queue.not_empty.notify()
                requeued = True
            elif int(item["generation"]) != int(_fleet_action_generation):
                stale_generation = True
            else:
                _fleet_action_current = {
                    "sequence": item["sequence"],
                    "action_name": item["action_name"],
                    "robot_ids": list(item["robot_ids"]),
                    "enqueued_at": item["enqueued_at"],
                    "started_at": time.time(),
                    "sync_id": item["sync_id"],
                    "status": "dispatching",
                    "robots": {},
                }
        if requeued:
            continue
        if stale_generation:
            _fleet_action_queue.task_done()
            continue
        try:
            _persist_fleet_action_queue()
            _publish_event("queue")
            execute_at_ms = (time.time() * 1000.0) + ALPHA_SYNC_LEAD_MS
            results = list(BROADCAST_EXECUTOR.map(
                lambda rid: _fleet_action_send_one(rid, item, execute_at_ms),
                item["robot_ids"],
            ))
            successful = [r["robot_id"] for r in results if r.get("ok")]
            dispatch_failures = {r["robot_id"]: str(r.get("error") or "Không gửi được hành động") for r in results if not r.get("ok")}
            with _fleet_action_lock:
                if _fleet_action_current and _fleet_action_current.get("sequence") == item["sequence"]:
                    _fleet_action_current["execute_at_ms"] = execute_at_ms
                    _fleet_action_current["dispatch_results"] = results
                    _fleet_action_current["status"] = "running" if successful else "failed"
            status, failures = _fleet_action_wait_barrier(item, successful) if successful else ("failed", {})
            failures = {**dispatch_failures, **failures}
            final_status = "failed" if failures and status == "done" else status
            finished = {
                "sequence": item["sequence"],
                "action_name": item["action_name"],
                "sync_id": item["sync_id"],
                "robot_ids": list(item["robot_ids"]),
                "status": final_status,
                "failures": failures,
                "finished_at": time.time(),
            }
            with _fleet_action_lock:
                _fleet_action_history.append(finished)
                del _fleet_action_history[:-20]
                if _fleet_action_current and _fleet_action_current.get("sequence") == item["sequence"]:
                    _fleet_action_current = None
            _persist_fleet_action_queue()
            _publish_event("queue")
            log.info("Fleet action sequence=%s action=%s status=%s targets=%s failures=%s", item["sequence"], item["action_name"], status, len(item["robot_ids"]), len(failures))
        except Exception as exc:
            log.exception("Fleet action worker failed sequence=%s: %s", item.get("sequence"), exc)
            with _fleet_action_lock:
                if _fleet_action_current and _fleet_action_current.get("sequence") == item.get("sequence"):
                    _fleet_action_current = None
        finally:
            _fleet_action_queue.task_done()





def broadcast_robot_command(target_ids: list[str], data: dict[str, Any]) -> list[dict[str, Any]]:
    """Fan realtime commands out concurrently; actions use the shared fleet FIFO."""
    if not target_ids:
        _sync_robot_connection_flags()
        with _state_lock:
            target_ids = [rid for rid, robot in robots.items() if robot.get("connected")]
    text = str(data.get("text", "")).strip()
    direction_name = str(data.get("direction", "")).upper()
    command = str(data.get("command", "")).lower()
    action_name = str(data.get("action", data.get("action_name", ""))).strip()
    step = max(1, min(int(data.get("step", 1)), 3))

    # Actions are enqueued once at fleet level. This is the key invariant that
    # prevents one worker from racing ahead of another and gives the UI one
    # canonical queue instead of N independent queues.
    if action_name:
        try:
            item = _enqueue_fleet_action(target_ids, action_name)
            return [{
                "robot_id": rid,
                "ok": True,
                "queued": True,
                "fleet_sequence": item["sequence"],
                "sync_id": item["sync_id"],
                "response": {"queued": True, "queue_kind": "fleet_action"},
            } for rid in item["robot_ids"]]
        except queue.Full:
            return [{"robot_id": rid, "ok": False, "error": "Hàng chờ chung đã đầy"} for rid in target_ids]
        except Exception as exc:
            return [{"robot_id": rid, "ok": False, "error": str(exc)} for rid in target_ids]

    if command in {"stop_action", "stop_all"}:
        _cancel_fleet_action_queue()
        # A shared queue is a fleet-wide invariant. Once it is cancelled, stop
        # every connected robot so no previously targeted unit can keep running
        # while the rest of the fleet has already advanced/reset.
        with _state_lock:
            target_ids = [rid for rid, robot in robots.items() if robot.get("connected")]

    if command == "stop_current_action":
        sequence, current_targets = _stop_current_fleet_action()
        if not sequence or not current_targets:
            return []

        def stop_current_one(rid: str) -> dict[str, Any]:
            slot = _slot_for_robot(rid, verify=False)
            if slot is None:
                return {"robot_id": rid, "ok": False, "error": "Robot chưa kết nối"}
            try:
                result = worker_request_at(slot["base_url"], "/api/stop-action", method="POST", payload={}, timeout=6)
                return {"robot_id": rid, "ok": bool(result.get("ok", False)), "worker_port": slot.get("port"), "response": result}
            except Exception as exc:
                return {"robot_id": rid, "ok": False, "worker_port": slot.get("port"), "error": str(exc)}

        results = list(BROADCAST_EXECUTOR.map(stop_current_one, current_targets))
        _mark_current_fleet_action_stopped(sequence)
        return results

    synchronize = bool(data.get("synchronize", True)) and len(target_ids) > 1
    sync_id = str(data.get("sync_id") or uuid.uuid4()) if synchronize else None
    try:
        execute_at_ms = float(data.get("execute_at_ms") or 0)
    except (TypeError, ValueError):
        execute_at_ms = 0.0
    if synchronize and execute_at_ms <= 0:
        execute_at_ms = (time.time() * 1000.0) + ALPHA_SYNC_LEAD_MS
    common = {}
    if sync_id:
        common["sync_id"] = sync_id
    if execute_at_ms > 0:
        common["execute_at_ms"] = execute_at_ms

    def send_one(rid: str) -> dict[str, Any]:
        # Low-latency path: trust the assigned worker and let that worker reject
        # the command if its SDK socket has actually gone away. A synchronous
        # /api/status preflight adds an avoidable HTTP round trip to every click.
        slot = _slot_for_robot(rid, verify=False)
        if slot is None:
            return {"robot_id": rid, "ok": False, "error": "Robot chưa kết nối"}
        try:
            if command == "stop_all":
                result = worker_request_at(slot["base_url"], "/api/stop-all", method="POST", payload={})
            elif command == "stop_tts":
                result = worker_request_at(slot["base_url"], "/api/stop-tts", method="POST", payload={})
            elif command == "stop_action":
                result = worker_request_at(slot["base_url"], "/api/stop-action", method="POST", payload={})
            elif text:
                result = worker_request_at(slot["base_url"], "/api/tts", method="POST", payload={"text": text[:1000], **common})
            elif action_name:
                result = worker_request_at(slot["base_url"], "/api/action", method="POST",
                                           payload={"action_name": action_name[:160], **common})
            elif direction_name in {"FORWARD", "BACKWARD", "LEFTWARD", "RIGHTWARD"}:
                result = worker_request_at(slot["base_url"], "/api/move", method="POST",
                                           payload={"direction": direction_name, "step": step, **common})
            else:
                return {"robot_id": rid, "ok": False, "error": "Unsupported broadcast command"}
            ok = bool(result.get("queued", result.get("ok", False)))
            return {"robot_id": rid, "ok": ok, "worker_port": slot["port"], "sync_id": sync_id,
                    "execute_at_ms": execute_at_ms or None, "response": result}
        except Exception as exc:
            return {"robot_id": rid, "ok": False, "worker_port": slot.get("port"), "error": str(exc)}

    if not target_ids:
        return []
    return list(BROADCAST_EXECUTOR.map(send_one, target_ids))


def _ble_request(path: str, *, method: str = "GET", timeout: float = BLE_BRIDGE_TIMEOUT) -> dict[str, Any]:
    base_url = windows_host_url()
    url = base_url + path
    request = Request(url, method=method, headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read()
            return json.loads(body or b"{}")
    except HTTPError as exc:
        try:
            body = exc.read()
            detail = json.loads(body or b"{}").get("error", str(exc))
        except Exception:
            detail = str(exc)
        raise RuntimeError(f"Windows BLE bridge lỗi: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(
            "Windows BLE bridge chưa chạy. Hãy chạy ble_bridge_windows.py bằng Python Windows trên cổng 8766."
        ) from exc
    except TimeoutError as exc:
        raise RuntimeError("Windows BLE bridge timeout") from exc


def bluetooth_status() -> dict[str, Any]:
    try:
        status = _ble_request("/api/status")
        return {
            "available": bool(status.get("available")),
            "backend": "windows",
            "bridge": True,
            "error": None,
        }
    except Exception as exc:
        return {
            "available": False,
            "backend": "windows",
            "bridge": False,
            "error": str(exc),
        }


def bluetooth_devices() -> list[dict[str, Any]]:
    # Only the explicit Quet Bluetooth button may bootstrap the local bridge.
    # LAN connect does not require BLE, and health/read-only pages never start it.
    from .ble_runtime import ensure_ble_bridge
    ensure_ble_bridge()
    result = _ble_request("/api/scan", method="POST", timeout=max(30.0, BLE_BRIDGE_TIMEOUT))
    if result.get("scan_error"):
        raise RuntimeError("Quét BLE thất bại: " + str(result["scan_error"])[:200])
    return list(result.get("devices", []))


def heartbeat_loop() -> None:
    """Synchronize bridge fleet state with every independent worker session."""
    while True:
        time.sleep(HEARTBEAT_INTERVAL)
        try:
            _sync_robot_connection_flags()
            _schedule_auto_reconnect()
            with _state_lock:
                active = [r for r in robots.values() if r.get("connected")]
            set_state(is_connected=bool(active), device=dict(active[-1]) if active else None, error=None)
            _publish_event("robots")
        except Exception as exc:
            log.warning("Worker-pool heartbeat failed: %s", exc)


def fleet_refresh_loop() -> None:
    """Refresh LAN inventory in the background so joins/losses reach every browser tab."""
    time.sleep(0.5)
    while True:
        started = time.monotonic()
        try:
            wifi_devices()
            _publish_event("robots")
        except Exception as exc:
            log.warning("Automatic fleet discovery failed: %s", exc)
        elapsed = time.monotonic() - started
        time.sleep(max(0.5, FLEET_REFRESH_INTERVAL - elapsed))


def release_robot() -> None:
    """Disconnect every connected robot. Kept for the legacy /api/release endpoint."""
    _sync_robot_connection_flags()
    with _state_lock:
        target_ids = [rid for rid, robot in robots.items() if robot.get("connected")]
    if target_ids:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(target_ids), ALPHA_WORKER_POOL_SIZE)) as pool:
            list(pool.map(disconnect_robot, target_ids))
    set_state(is_connected=False, error=None)


def _system_health_snapshot() -> dict[str, Any]:
    """Bounded, read-only checks: never scans a LAN or touches robot hardware."""
    with _state_lock:
        robot_rows = [dict(item) for item in robots.values()]
    with _worker_pool_lock:
        slot_rows = [
            {"port": slot.get("port"), "assigned": bool(slot.get("robot_id"))}
            for slot in _worker_slots.values()
        ]
    track_count = sum(
        (LISTENING_DIR / entry["filename"]).is_file()
        for entry in LISTENING_TRACKS.values()
    )
    return collect_health(
        robot_rows=robot_rows, slot_rows=slot_rows,
        asr_enabled=ALPHA_MULTILINGUAL_ASR_ENABLED,
        asr_url=os.getenv("ALPHA_MULTILINGUAL_ASR_URL", "http://127.0.0.1:8798"),
        ble_url=BLE_BRIDGE_URL or f"http://127.0.0.1:{BLE_BRIDGE_PORT}",
        worker_url=ALPHA_WORKER_URL or f"http://127.0.0.1:{ALPHA_WORKER_PORT}",
        camera_helper_available=(Path(__file__).resolve().parent / "tools" / "camera" / "silent_preview.dex").is_file(),
        listening_track_count=track_count,
        auth_required=_auth_required(),
    )



_runtime_lock = threading.Lock()
_runtime_started = False

def start_runtime():
    """Start in-process coordination, never a second HTTP website."""
    global _runtime_started, CONTROL_PIN
    with _runtime_lock:
        if _runtime_started:
            return
        if _auth_required():
            if not CONTROL_PIN and (ROBOT_RUNTIME / "control.pin").is_file():
                CONTROL_PIN = (ROBOT_RUNTIME / "control.pin").read_text(encoding="ascii").strip()
            if not re.fullmatch(r"[0-9]{6}", CONTROL_PIN):
                raise RuntimeError("Chế độ PIN cần mã điều khiển hợp lệ.")
        _restore_known_robots()
        # Restore queued actions only paused; operator must explicitly resume.
        _restore_fleet_action_queue()
        _set_fleet_action_paused(True)
        threading.Thread(target=_fleet_action_worker, name="alpha-fleet-action-worker", daemon=True).start()
        threading.Thread(target=heartbeat_loop, daemon=True, name="alpha-mini-heartbeat").start()
        _runtime_started=True
