"""
Alpha Mini Windows Worker

Run this on Windows where Alpha Mini and WiFi are physically available.
The WSL bridge should call this service instead of running SDK discovery inside WSL.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import sys
import socket
import struct
import subprocess
import ipaddress
import concurrent.futures
import threading
import time
import queue
import heapq
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, quote
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

# Alpha Mini SDK contains old generated protobuf files.
# Force legacy Python protobuf runtime compatibility before importing SDK.
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

from mini import mini_sdk as sdk

HOST = os.getenv("ALPHA_WORKER_HOST", "0.0.0.0")
PORT = int(os.getenv("ALPHA_WORKER_PORT", "8770"))
# SDK UDP discovery can hang when routers block broadcast. Keep it short and use LAN fallback.
DISCOVERY_TIMEOUT = int(os.getenv("ALPHA_DISCOVERY_TIMEOUT", "5"))
# Connection profile. Discovery must never depend on a remembered robot IP.
# An IP is accepted only when the operator explicitly supplies ALPHA_ROBOT_IP.
# The EDU name is metadata/identity hint, not a network locator.
DEFAULT_ALPHA_ROBOT_IP = ""
# Fleet discovery must not be tied to one remembered EDU serial. Robot identity
# comes from mDNS/BLE and can contain many Alpha Mini units at once.
DEFAULT_ALPHA_TARGET_EDU = ""
DEFAULT_ALPHA_ROBOT_TYPE = "EDU"
DEFAULT_ALPHA_SDK_TCP_PORT = 8800

ALPHA_ROBOT_IP = os.getenv("ALPHA_ROBOT_IP", DEFAULT_ALPHA_ROBOT_IP).strip()
ALPHA_TARGET_EDU = os.getenv("ALPHA_TARGET_EDU", DEFAULT_ALPHA_TARGET_EDU).strip()
ALPHA_ROBOT_TYPE = os.getenv("ALPHA_ROBOT_TYPE", DEFAULT_ALPHA_ROBOT_TYPE).strip().upper()
DISCOVERY_RETRY = int(os.getenv("ALPHA_DISCOVERY_RETRY", "3"))
DISCOVERY_RESULT_CACHE_TTL = float(os.getenv("ALPHA_DISCOVERY_RESULT_CACHE_TTL", "5"))
# Alpha Mini SDK's WebSocket control endpoint. Discovered from the installed SDK
# implementation (websocket_client.connect default port=8800).
ALPHA_SDK_TCP_PORT = int(os.getenv("ALPHA_SDK_TCP_PORT", str(DEFAULT_ALPHA_SDK_TCP_PORT)))
LAN_CHECK_TIMEOUT = float(os.getenv("ALPHA_LAN_CHECK_TIMEOUT", "0.25"))
LAN_CHECK_WORKERS = max(1, int(os.getenv("ALPHA_LAN_CHECK_WORKERS", "64")))
LAN_CHECK_MAX_HOSTS = max(16, int(os.getenv("ALPHA_LAN_CHECK_MAX_HOSTS", "1024")))
LAN_CHECK_VERIFY_LIMIT = max(1, int(os.getenv("ALPHA_LAN_CHECK_VERIFY_LIMIT", "16")))
LAN_DISCOVERY_TCP_PORTS = tuple(
    int(value.strip())
    for value in os.getenv("ALPHA_LAN_DISCOVERY_TCP_PORTS", "80,443,8080,8443,8800,8765,8770").split(",")
    if value.strip().isdigit()
)
LAN_DISCOVERY_TCP_TIMEOUT = float(os.getenv("ALPHA_LAN_DISCOVERY_TCP_TIMEOUT", "0.18"))
WINDOWS_NET_CONTEXT_CACHE_TTL = float(os.getenv("ALPHA_WINDOWS_NET_CONTEXT_CACHE_TTL", "60"))
MDNS_SCAN_TIMEOUT = float(os.getenv("ALPHA_MDNS_SCAN_TIMEOUT", "3.5"))
MDNS_RESULT_CACHE_TTL = float(os.getenv("ALPHA_MDNS_RESULT_CACHE_TTL", "5"))
MDNS_DEVICE_RETENTION = float(os.getenv("ALPHA_MDNS_DEVICE_RETENTION", "120"))
LAN_HEALTH_CACHE_TTL = float(os.getenv("ALPHA_LAN_HEALTH_CACHE_TTL", "4"))
ACTION_LIST_CACHE_TTL = float(os.getenv("ALPHA_ACTION_LIST_CACHE_TTL", "300"))
AUTO_CONNECT = os.getenv("ALPHA_AUTO_CONNECT", "false").lower() == "true"
AUTO_RECONNECT = os.getenv("ALPHA_AUTO_RECONNECT", "false").lower() == "true"
AUTO_CONNECT_INTERVAL = max(1.0, float(os.getenv("ALPHA_AUTO_CONNECT_INTERVAL", "4")))
MULTILINGUAL_ASR_URL = os.getenv("ALPHA_MULTILINGUAL_ASR_URL", "http://127.0.0.1:8798").rstrip("/")
ALPHA_PC_LAN_IP = os.getenv("ALPHA_PC_LAN_IP", "").strip()
BATTERY_CALLBACK_PORT = int(os.getenv("ALPHA_BATTERY_CALLBACK_PORT", str(8890 + max(0, PORT - 8770))))
BATTERY_PROBE_TIMEOUT = max(3.0, float(os.getenv("ALPHA_BATTERY_PROBE_TIMEOUT", "12")))
BATTERY_CACHE_TTL = max(5.0, float(os.getenv("ALPHA_BATTERY_CACHE_TTL", "20")))
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SOUND_TRACKING_ENABLED = os.getenv("ALPHA_SOUND_TRACKING_ENABLED", "false").lower() == "true"
SOUND_TRACKING_DEPLOYER = os.path.join(PROJECT_ROOT, "tools", "sound_direction", "deploy_probe.py")
SOUND_TRACKING_DEPLOY_TIMEOUT = max(8.0, float(os.getenv("ALPHA_SOUND_TRACKING_DEPLOY_TIMEOUT", "30")))
SILENT_CAMERA_DEX_PATH = os.path.join(PROJECT_ROOT, "tools", "camera", "silent_sauron_shot.dex")
SILENT_CAMERA_FRAME_INTERVAL = max(0.8, float(os.getenv("ALPHA_SILENT_CAMERA_FRAME_INTERVAL", "1.05")))
SILENT_CAMERA_FIRST_FRAME_TIMEOUT = max(6.0, float(os.getenv("ALPHA_SILENT_CAMERA_FIRST_FRAME_TIMEOUT", "18")))
MULTILINGUAL_ASR_ENABLED = os.getenv("ALPHA_MULTILINGUAL_ASR_ENABLED", "true").lower() == "true"
MULTILINGUAL_ASR_RESULT_TIMEOUT = max(15.0, min(150.0, float(os.getenv("ALPHA_ASR_RESULT_TIMEOUT", "55"))))
MULTILINGUAL_ASR_PROMPT = os.getenv(
    "ALPHA_MULTILINGUAL_ASR_PROMPT",
    "Dong Nai City, Đồng Nai, Biên Hòa, DNTU, Dong Nai Technology University, Vietnam, Việt Nam",
).strip()[:800]
SDK_CONNECT_TIMEOUT = max(3.0, float(os.getenv("ALPHA_SDK_CONNECT_TIMEOUT", "12")))
SDK_CONNECT_RETRIES = max(1, int(os.getenv("ALPHA_SDK_CONNECT_RETRIES", "2")))
FAST_MOVE = os.getenv("ALPHA_FAST_MOVE", "true").lower() == "true"
FAST_MOVE_FALLBACK_ACK = os.getenv("ALPHA_FAST_MOVE_FALLBACK_ACK", "true").lower() == "true"
FAST_ACTION = os.getenv("ALPHA_FAST_ACTION", "false").lower() == "true"
FAST_ACTION_FALLBACK_ACK = os.getenv("ALPHA_FAST_ACTION_FALLBACK_ACK", "true").lower() == "true"
SERIAL_ACTIONS = os.getenv("ALPHA_SERIAL_ACTIONS", "true").lower() == "true"
ACTION_EXEC_TIMEOUT = max(10.0, float(os.getenv("ALPHA_ACTION_EXEC_TIMEOUT", "180")))
FAST_TTS = os.getenv("ALPHA_FAST_TTS", "true").lower() == "true"
FAST_TTS_FALLBACK_ACK = os.getenv("ALPHA_FAST_TTS_FALLBACK_ACK", "true").lower() == "true"
SYNC_SPIN_MS = max(0.0, min(float(os.getenv("ALPHA_SYNC_SPIN_MS", "2.0")), 10.0))
ALPHA_MDNS_SERVICE_TYPES = (
    "_Edu_mini_channel_server._tcp.local.",
    "_Mini_mini_channel_server._tcp.local.",
    "_Dedu_mini_channel_server._tcp.local.",
    "_Kor_mini_channel_server._tcp.local.",
)

logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("alpha-mini-worker")


def _set_sdk_robot_type() -> str:
    """Apply the configured Alpha Mini SDK robot type and return the value used."""
    robot_type = getattr(sdk.RobotType, ALPHA_ROBOT_TYPE, None)
    if robot_type is None:
        raise ValueError(f"Unsupported ALPHA_ROBOT_TYPE: {ALPHA_ROBOT_TYPE}")
    sdk.set_robot_type(robot_type)
    return ALPHA_ROBOT_TYPE


def _patch_alphamini_websocket_compat() -> None:
    """Adapt the bundled SDK to modern ``websockets`` without editing site-packages."""
    try:
        import mini.channels.websocket_client as ws_client

        original_alive = ws_client._UBTWebSocketClient.alive.fget

        def compatible_alive(self):
            client = self._client
            if not client:
                return False
            closed = getattr(client, "closed", None)
            if closed is not None:
                return not closed
            client_state = getattr(client, "state", None)
            state_value = getattr(client_state, "value", None)
            state_name = getattr(client_state, "name", "")
            if state_value is not None or state_name:
                return state_value == 1 or str(state_name).upper() == "OPEN"
            return bool(original_alive(self)) if original_alive is not None else True

        ws_client._UBTWebSocketClient.alive = property(compatible_alive)
        log.info("Alpha Mini SDK WebSocket compatibility patch applied")
    except (ImportError, AttributeError) as exc:
        log.warning("Alpha Mini WebSocket compatibility patch unavailable: %s", exc)


_patch_alphamini_websocket_compat()

state = {
    "connected": False,
    "device": None,
    "last_error": None,
    "last_seen": 0,
    "last_command": None,
    "current_command": None,
    "current_action": None,
    "last_command_latency_ms": None,
    "command_count": 0,
    "dropped_move_count": 0,
    "dropped_command_count": 0,
    "interrupt_count": 0,
    "auto_connect_enabled": AUTO_CONNECT,
    "auto_reconnect_enabled": AUTO_RECONNECT,
    "auto_connect_paused": False,
    "last_auto_connect": None,
    "reconnect_count": 0,
    "volume": None,
    "volume_source": None,
    "volume_raw": None,
    "volume_min": None,
    "volume_max": None,
    "volume_updated_at": None,
    "volume_verified": False,
    "battery": None,
    "battery_status": None,
    "battery_updated_at": None,
    "sound_tracking_enabled": SOUND_TRACKING_ENABLED,
    "sound_tracking_state": "idle",
    "sound_tracking_error": None,
    "sound_tracking_address": None,
    "sound_tracking_updated_at": None,
}
lock = threading.RLock()
connect_lock = threading.Lock()
windows_net_context_lock = threading.Lock()
windows_net_context_cache = {"value": None, "expires_at": 0.0}
discovery_lock = threading.Lock()
discovery_cache = {"value": None, "expires_at": 0.0}
mdns_scan_lock = threading.Lock()
mdns_scan_cache = {"value": None, "expires_at": 0.0}
mdns_inventory = {}
lan_health_lock = threading.Lock()
lan_health_cache = {"value": None, "expires_at": 0.0}
action_list_lock = threading.Lock()
action_list_cache = {"value": None, "expires_at": 0.0}
battery_callback_lock = threading.Lock()
battery_callback_waiters = {}
battery_callback_server = None
battery_callback_port = BATTERY_CALLBACK_PORT
camera_callback_lock = threading.Lock()
camera_callback_waiters = {}
camera_capture_lock = threading.Lock()
camera_httpd_lock = threading.Lock()
camera_httpd_cache = {"address": "", "info": None, "expires_at": 0.0}
camera_frame_state = {
    "verified_at": 0.0,
    "bytes": 0,
    "width": 0,
    "height": 0,
    "pic_path": "",
    "capture_ms": None,
    "source": "sauron-template-preview",
    "last_error": None,
}
camera_stream_lock = threading.RLock()
camera_stream_condition = threading.Condition(camera_stream_lock)
camera_stream_state = {
    "running": False,
    "thread": None,
    "stop_event": None,
    "listener_socket": None,
    "client_socket": None,
    "jpeg": None,
    "sequence": 0,
    "updated_at": 0.0,
    "updated_monotonic": 0.0,
    "effective_fps": 0.0,
    "last_error": None,
}

def _start_sound_tracking(address: str) -> None:
    """Deploy and start robot-side DOA head tracking for the explicitly connected Mini."""
    if not SOUND_TRACKING_ENABLED:
        return
    target = str(address or "").strip()
    if not target:
        return

    with lock:
        state["sound_tracking_state"] = "starting"
        state["sound_tracking_error"] = None
        state["sound_tracking_address"] = target
        state["sound_tracking_updated_at"] = time.time()

    def _deploy() -> None:
        try:
            if not os.path.isfile(SOUND_TRACKING_DEPLOYER):
                raise FileNotFoundError(SOUND_TRACKING_DEPLOYER)
            completed = subprocess.run(
                [sys.executable, SOUND_TRACKING_DEPLOYER, target],
                cwd=PROJECT_ROOT,
                capture_output=True,
                text=True,
                timeout=SOUND_TRACKING_DEPLOY_TIMEOUT,
                check=False,
            )
            output = ((completed.stdout or "") + (completed.stderr or "")).strip()
            if completed.returncode != 0:
                raise RuntimeError(output[-1200:] or f"deployer exit {completed.returncode}")
            if "RUN (0" not in output:
                raise RuntimeError(output[-1200:] or "robot runner did not confirm startup")
            with lock:
                state["sound_tracking_state"] = "running"
                state["sound_tracking_error"] = None
                state["sound_tracking_updated_at"] = time.time()
            log.info("Sound tracking started on %s", target)
        except Exception as exc:
            with lock:
                state["sound_tracking_state"] = "error"
                state["sound_tracking_error"] = str(exc)[:1200]
                state["sound_tracking_updated_at"] = time.time()
            log.warning("Sound tracking start failed on %s: %s", target, exc)

    threading.Thread(target=_deploy, name=f"sound-track-{target}", daemon=True).start()


def _get_cached_windows_net_context():
    with windows_net_context_lock:
        cached = windows_net_context_cache.get("value")
        if cached and windows_net_context_cache.get("expires_at", 0.0) > time.monotonic():
            return dict(cached)
    return None


def _remember_windows_net_context(context):
    if context:
        with windows_net_context_lock:
            windows_net_context_cache["value"] = dict(context)
            windows_net_context_cache["expires_at"] = time.monotonic() + WINDOWS_NET_CONTEXT_CACHE_TTL
    return context


class SDKExecutor:
    """Keep one asyncio loop alive for the stateful Alpha Mini SDK."""
    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, name="alpha-sdk-loop", daemon=True)
        self.thread.start()

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def submit(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def call(self, coro, timeout=30):
        future = self.submit(coro)
        try:
            return future.result(timeout=timeout)
        except concurrent.futures.TimeoutError as exc:
            # result(timeout=...) does not cancel the coroutine by itself. Leaving
            # a timed-out sdk.connect() running creates overlapping reconnects that
            # close each other's singleton WebSocket session a few seconds later.
            future.cancel()
            raise TimeoutError(f"Alpha Mini SDK operation timed out after {timeout}s") from exc


sdk_executor = SDKExecutor()
command_queue = queue.PriorityQueue(maxsize=64)
action_queue = queue.Queue(maxsize=64)
command_seq = 0
command_lock = threading.Lock()
command_generation = {"move": 0, "action": 0, "tts": 0}
action_runtime_lock = threading.Lock()
action_runtime = {"future": None, "sequence": None}


def run(coro, timeout=30):
    return sdk_executor.call(coro, timeout=timeout)


settings_lock = threading.Lock()
speech_lock = threading.Lock()


def _protobuf_varint_field(data: bytes, target_field: int, default=0):
    """Read a protobuf varint field without requiring a regenerated SDK schema."""
    data = bytes(data or b"")
    i = 0

    def read_varint(pos):
        value = 0
        shift = 0
        while pos < len(data) and shift < 70:
            byte = data[pos]
            pos += 1
            value |= (byte & 0x7F) << shift
            if not (byte & 0x80):
                return value, pos
            shift += 7
        raise ValueError("invalid protobuf varint")

    try:
        while i < len(data):
            key, i = read_varint(i)
            field = key >> 3
            wire = key & 7
            if wire == 0:
                value, i = read_varint(i)
                if field == target_field:
                    return value
            elif wire == 1:
                i += 8
            elif wire == 2:
                length, i = read_varint(i)
                i += length
            elif wire == 5:
                i += 4
            else:
                break
    except Exception:
        return default
    return default


async def _camera_snapshot_request():
    """Capture one real camera frame and return the robot-side JPEG path."""
    from mini.pb2.codemao_takepicture_pb2 import TakePictureRequest, TakePictureResponse

    request = TakePictureRequest()
    request.type = 0
    message = await sdk.websocket.send_msg(9, request, 23)
    if message is None:
        raise TimeoutError("Alpha Mini camera CMD 9 returned no response")
    body = bytes(message.bodyData)
    response = TakePictureResponse()
    response.ParseFromString(body)
    return {
        "status": "Success" if bool(response.isSuccess) else "Failed",
        "is_success": bool(response.isSuccess),
        "code": int(response.code),
        "pic_path": str(response.picPath or ""),
        # Firmware V1.x adds TakePictureResponse.port as protobuf field 4,
        # while the bundled Python SDK schema only declares fields 1-3.
        "port": int(_protobuf_varint_field(body, 4, 0) or 0),
        "request_command": 9,
        "response_command": int(message.header.command),
    }


async def _camera_server_info_request():
    """Start/query the robot HTTP file service through CodeMao CMD 36."""
    from mini.pb2.codemao_getserverinfo_pb2 import GetServerInfoRequest, GetServerInfoResponse

    request = GetServerInfoRequest()
    message = await sdk.websocket.send_msg(36, request, 23)
    if message is None:
        raise TimeoutError("Alpha Mini camera CMD 36 returned no response")
    response = GetServerInfoResponse()
    response.ParseFromString(bytes(message.bodyData))
    return {
        "is_success": bool(response.isSuccess),
        "code": int(response.resultCode),
        "host": str(response.host or "").strip(),
        "request_command": 36,
        "response_command": int(message.header.command),
    }


JPEG_SOI = bytes((0xFF, 0xD8))
JPEG_EOI = bytes((0xFF, 0xD9))


def _jpeg_dimensions(data: bytes):
    if len(data) < 4 or not data.startswith(b"\xff\xd8"):
        raise RuntimeError(f"Robot camera returned invalid JPEG ({len(data)} bytes)")
    i = 2
    sof = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        while i < len(data) and data[i] == 0xFF:
            i += 1
        if i >= len(data):
            break
        marker = data[i]
        i += 1
        if marker in {0x01, 0xD8, 0xD9} or 0xD0 <= marker <= 0xD7:
            continue
        if i + 2 > len(data):
            break
        size = int.from_bytes(data[i:i + 2], "big")
        if size < 2 or i + size > len(data):
            break
        if marker in sof and size >= 7:
            height = int.from_bytes(data[i + 3:i + 5], "big")
            width = int.from_bytes(data[i + 5:i + 7], "big")
            if width > 0 and height > 0:
                return width, height
        i += size
    raise RuntimeError("Robot camera JPEG has no readable SOF dimensions")


def _camera_push_script(callback_url: str, pic_path: str) -> bytes:
    lines = [
        "import os, urllib.request",
        "raw_path=" + repr(pic_path),
        "raw_path=raw_path[7:] if raw_path.startswith('file://') else raw_path",
        "candidates=[]",
        "for p in (raw_path, '/' + raw_path.lstrip('/'), '/sdcard/' + raw_path.lstrip('/')):",
        "    if p and p not in candidates: candidates.append(p)",
        "path=next((p for p in candidates if os.path.isfile(p)), None)",
        "if not path: raise IOError('camera file not found: ' + repr(candidates))",
        "data=open(path,'rb').read()",
        "req=urllib.request.Request(" + repr(callback_url) + ",data=data,headers={'Content-Type':'image/jpeg'},method='POST')",
        "urllib.request.urlopen(req,timeout=15).read()",
        "try: os.remove(path)",
        "except OSError: pass",
    ]
    return ("\n".join(lines) + "\n").encode("utf-8")


def _camera_server_info(address: str, timeout: float = 8.0, force: bool = False):
    now = time.monotonic()
    with camera_httpd_lock:
        cached_address = str(camera_httpd_cache.get("address") or "")
        cached_info = camera_httpd_cache.get("info")
        expires_at = float(camera_httpd_cache.get("expires_at") or 0.0)
        if not force and cached_address == address and cached_info and expires_at > now:
            return dict(cached_info)

    info = run(_camera_server_info_request(), timeout=min(12.0, max(5.0, timeout)))
    if not info.get("is_success") or not info.get("host"):
        raise RuntimeError(f"Camera HTTPD unavailable: {info}")
    with camera_httpd_lock:
        camera_httpd_cache.update({
            "address": address,
            "info": dict(info),
            "expires_at": time.monotonic() + 60.0,
        })
    return info


def _camera_fetch_httpd(address: str, shot: dict, timeout: float = 8.0):
    """Fetch the CMD 9 JPEG from the firmware HTTPD announced by CMD 36."""
    info = _camera_server_info(address, timeout=timeout)
    raw_host = str(info.get("host") or "").strip()
    base = raw_host if "://" in raw_host else "http://" + raw_host
    parsed = urlparse(base)
    hostname = parsed.hostname or address
    port = int(shot.get("port") or 0)

    bases = []
    def add_base(candidate):
        candidate = str(candidate or "").rstrip("/")
        if candidate and candidate not in bases:
            bases.append(candidate)

    add_base(base)
    # Some builds report a loopback/wildcard HTTPD host; translate that to the
    # robot's actual LAN address while preserving the announced port.
    if parsed.port and hostname in {"127.0.0.1", "0.0.0.0", "localhost", "::1"}:
        add_base(f"http://{address}:{parsed.port}")
    if port:
        add_base(f"http://{address}:{port}")
        if hostname and hostname not in {"127.0.0.1", "0.0.0.0", "localhost", "::1"}:
            add_base(f"http://{hostname}:{port}")

    raw_path = str(shot.get("pic_path") or "").strip()
    path_variants = []
    for candidate in (
        raw_path,
        raw_path[7:] if raw_path.startswith("file://") else raw_path,
        raw_path.replace("/sdcard/", "/", 1) if raw_path.startswith("/sdcard/") else raw_path,
        "/" + raw_path.rsplit("/", 1)[-1] if raw_path else "",
    ):
        if candidate:
            candidate = "/" + candidate.lstrip("/")
            if candidate not in path_variants:
                path_variants.append(candidate)

    errors = []
    for base_url in bases:
        for path in path_variants:
            url = base_url + quote(path, safe="/:@?&=+$,;~-._")
            try:
                request = Request(url, headers={"Cache-Control": "no-cache", "Pragma": "no-cache"})
                with urlopen(request, timeout=min(8.0, max(2.0, timeout))) as response:
                    body = response.read(8 * 1024 * 1024 + 1)
                if 1024 <= len(body) <= 8 * 1024 * 1024 and body.startswith(JPEG_SOI) and body.endswith(JPEG_EOI):
                    return body, url, info
                errors.append(f"{url}: invalid JPEG ({len(body)} bytes)")
            except Exception as exc:
                errors.append(f"{url}: {exc}")

    # Do not keep a bad/stale endpoint for the next frame.
    with camera_httpd_lock:
        if str(camera_httpd_cache.get("address") or "") == address:
            camera_httpd_cache.update({"address": "", "info": None, "expires_at": 0.0})
    raise RuntimeError("Camera HTTPD fetch failed: " + " | ".join(errors[-8:]))


def _camera_pull_snapshot(timeout: float = 25.0):
    device = _require_connected_robot()
    address = str(device.get("address") or "").strip()
    if not address:
        raise RuntimeError("Connected robot IP is unavailable")
    started = time.monotonic()
    shot = run(_camera_snapshot_request(), timeout=min(35.0, max(8.0, timeout)))
    if not shot.get("is_success") or not shot.get("pic_path"):
        raise RuntimeError(f"Camera capture failed: {shot}")

    # Fast path: PcCodeMao CMD 36 starts the robot's file HTTPD. Once its host
    # is known, subsequent CMD 9 JPEGs can be read without uploading a helper
    # script for every frame.
    httpd_error = None
    try:
        jpeg, source_url, server_info = _camera_fetch_httpd(
            address, shot, timeout=min(8.0, max(3.0, timeout))
        )
        width, height = _jpeg_dimensions(jpeg)
        capture_ms = int((time.monotonic() - started) * 1000)
        with camera_callback_lock:
            camera_frame_state.update({
                "verified_at": time.time(),
                "bytes": len(jpeg),
                "width": width,
                "height": height,
                "pic_path": str(shot.get("pic_path") or ""),
                "capture_ms": capture_ms,
                "source": "cmd9+cmd36-httpd",
                "source_url": source_url,
                "last_error": None,
            })
        return {
            "jpeg": jpeg,
            "shot": {**shot, "server_info": server_info},
            "width": width,
            "height": height,
            "capture_ms": capture_ms,
        }
    except Exception as exc:
        httpd_error = exc

    # Compatibility fallback: use the robot Python-tool service on 8801 to read
    # the captured JPEG and POST it back to this worker.
    callback_port = _start_battery_callback_server()
    callback_ip = _local_ip_for_robot(address)
    token = os.urandom(16).hex()
    waiter = {"event": threading.Event(), "data": None, "expected_ip": address, "content_type": ""}
    with camera_callback_lock:
        camera_callback_waiters[token] = waiter
    callback_url = f"http://{callback_ip}:{callback_port}/camera/{token}"
    filename = f"alphamini_camera_pull_{PORT}.py"
    try:
        _pypi_script_command(
            address, 8, filename,
            _camera_push_script(callback_url, str(shot["pic_path"])),
            timeout=min(12.0, timeout),
        )
        _pypi_script_command(address, 10, filename, None, timeout=min(12.0, timeout))
        if not waiter["event"].wait(timeout):
            raise TimeoutError(f"Robot camera JPEG callback timed out after {timeout}s")
        jpeg = bytes(waiter.get("data") or b"")
        if (
            len(jpeg) < 1024
            or len(jpeg) > 8 * 1024 * 1024
            or not jpeg.startswith(JPEG_SOI)
            or not jpeg.endswith(JPEG_EOI)
        ):
            raise RuntimeError(f"Robot camera returned invalid JPEG ({len(jpeg)} bytes)")
        width, height = _jpeg_dimensions(jpeg)
        capture_ms = int((time.monotonic() - started) * 1000)
        with camera_callback_lock:
            camera_frame_state.update({
                "verified_at": time.time(),
                "bytes": len(jpeg),
                "width": width,
                "height": height,
                "pic_path": str(shot.get("pic_path") or ""),
                "capture_ms": capture_ms,
                "source": "cmd9-8801-callback",
                "last_error": None,
            })
        return {
            "jpeg": jpeg,
            "shot": shot,
            "width": width,
            "height": height,
            "capture_ms": capture_ms,
        }
    except Exception as callback_exc:
        combined = f"CMD36 HTTPD failed: {httpd_error}; 8801 camera callback failed: {callback_exc}"
        with camera_callback_lock:
            camera_frame_state["last_error"] = combined
        raise RuntimeError(combined) from callback_exc
    finally:
        with camera_callback_lock:
            camera_callback_waiters.pop(token, None)


def _camera_stream_public_state():
    with camera_stream_condition:
        updated_at = float(camera_stream_state.get("updated_at") or 0.0)
        return {
            "running": bool(camera_stream_state.get("running")),
            "has_frame": bool(camera_stream_state.get("jpeg")),
            "sequence": int(camera_stream_state.get("sequence") or 0),
            "updated_at": updated_at,
            "frame_age_ms": max(0, int((time.time() - updated_at) * 1000)) if updated_at else None,
            "effective_fps": round(float(camera_stream_state.get("effective_fps") or 0.0), 3),
            "last_error": camera_stream_state.get("last_error"),
        }


def _silent_preview_runner_script(callback_ip: str, callback_port: int) -> bytes:
    """Launch the Android Messenger preview subscriber inside the robot."""
    lines = [
        "import os, subprocess, time",
        "base='/storage/emulated/0/Android/data/com.ubt.pccodemao/files/pyscripts'",
        "dex=base+'/alphamini_silent_preview.dex'",
        "env=os.environ.copy()",
        "env['PATH']='/system/bin:/system/xbin:/vendor/bin:/data/data/com.termux/files/usr/bin:'+env.get('PATH','')",
        "env['CLASSPATH']=dex",
        "subprocess.call(\"pkill -f 'SilentPreviewBridge' >/dev/null 2>&1\", shell=True)",
        "time.sleep(0.3)",
        "binary='/system/bin/app_process64' if os.path.exists('/system/bin/app_process64') else '/system/bin/app_process'",
        "log=open('/sdcard/alphamini_silent_preview.log','wb')",
        "p=subprocess.Popen([binary,'/system/bin','SilentPreviewBridge'," + repr(callback_ip) + "," + repr(str(int(callback_port))) + "],env=env,stdout=log,stderr=subprocess.STDOUT)",
        "open('/sdcard/alphamini_silent_preview.pid','w').write(str(p.pid))",
        "print(p.pid)",
    ]
    return ("\n".join(lines) + "\n").encode("utf-8")


def _silent_preview_recv_exact(conn: socket.socket, size: int, stop_event: threading.Event):
    data = bytearray()
    while len(data) < size and not stop_event.is_set():
        try:
            chunk = conn.recv(size - len(data))
        except socket.timeout:
            continue
        if not chunk:
            raise EOFError("Silent preview socket closed")
        data.extend(chunk)
    if len(data) != size:
        return None
    return bytes(data)


def _camera_stream_loop(stop_event: threading.Event):
    """Receive Sauron TEMPLATE_PREVIEW frames; never invoke TakePicture/CMD 9."""
    listener = None
    conn = None
    try:
        device = _require_connected_robot()
        address = str(device.get("address") or "").strip()
        if not address:
            raise RuntimeError("Connected robot IP is unavailable")

        dex_path = os.path.abspath(os.path.join(
            os.path.dirname(__file__), "..", "..", "tools", "camera", "silent_preview.dex"
        ))
        if not os.path.isfile(dex_path):
            raise RuntimeError(f"Silent preview bridge DEX missing: {dex_path}")
        with open(dex_path, "rb") as fh:
            dex_bytes = fh.read()
        if len(dex_bytes) < 1024:
            raise RuntimeError("Silent preview bridge DEX is invalid")

        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("0.0.0.0", 0))
        listener.listen(1)
        listener.settimeout(1.0)
        callback_port = int(listener.getsockname()[1])
        callback_ip = _local_ip_for_robot(address)

        with camera_stream_condition:
            camera_stream_state["listener_socket"] = listener
            camera_stream_state["last_error"] = None
            camera_stream_condition.notify_all()

        dex_name = "alphamini_silent_preview.dex"
        runner_name = f"alphamini_silent_preview_{PORT}.py"
        _pypi_script_command(address, 8, dex_name, dex_bytes, timeout=15.0)
        _pypi_script_command(
            address, 8, runner_name,
            _silent_preview_runner_script(callback_ip, callback_port),
            timeout=12.0,
        )
        _pypi_script_command(address, 10, runner_name, None, timeout=15.0)

        deadline = time.monotonic() + 25.0
        while conn is None and not stop_event.is_set() and time.monotonic() < deadline:
            try:
                conn, _peer = listener.accept()
            except socket.timeout:
                continue
        if conn is None:
            raise TimeoutError("Silent preview bridge did not connect back from Alpha Mini")
        conn.settimeout(1.0)
        with camera_stream_condition:
            camera_stream_state["client_socket"] = conn

        magic = _silent_preview_recv_exact(conn, 4, stop_event)
        if magic is None or struct.unpack(">I", magic)[0] != 0x414D5350:
            raise RuntimeError("Silent preview bridge returned invalid handshake")

        previous_frame_at = None
        while not stop_event.is_set():
            header = _silent_preview_recv_exact(conn, 12, stop_event)
            if header is None:
                break
            width, height, frame_size = struct.unpack(">III", header)
            if not (1 <= width <= 4096 and 1 <= height <= 4096 and 1024 <= frame_size <= 4 * 1024 * 1024):
                raise RuntimeError(
                    f"Silent preview returned invalid frame header {width}x{height} size={frame_size}"
                )
            jpeg = _silent_preview_recv_exact(conn, frame_size, stop_event)
            if jpeg is None:
                break
            if not jpeg.startswith(JPEG_SOI) or not jpeg.endswith(JPEG_EOI):
                raise RuntimeError(f"Silent preview returned invalid JPEG ({len(jpeg)} bytes)")

            now_mono = time.monotonic()
            fps = 0.0
            if previous_frame_at is not None and now_mono > previous_frame_at:
                fps = 1.0 / (now_mono - previous_frame_at)
            previous_frame_at = now_mono
            now = time.time()
            with camera_stream_condition:
                sequence = int(camera_stream_state.get("sequence") or 0) + 1
                camera_stream_state.update({
                    "running": True,
                    "jpeg": jpeg,
                    "sequence": sequence,
                    "updated_at": now,
                    "updated_monotonic": now_mono,
                    "effective_fps": fps,
                    "last_error": None,
                })
                camera_stream_condition.notify_all()
            with camera_callback_lock:
                camera_frame_state.update({
                    "verified_at": now,
                    "bytes": len(jpeg),
                    "width": int(width),
                    "height": int(height),
                    "pic_path": "",
                    "capture_ms": None,
                    "source": "sauron-template-preview",
                    "last_error": None,
                })
    except Exception as exc:
        log.warning("Silent camera preview ended: %s", exc)
        with camera_stream_condition:
            camera_stream_state["last_error"] = str(exc)
            camera_stream_condition.notify_all()
        with camera_callback_lock:
            camera_frame_state["last_error"] = str(exc)
    finally:
        for sock in (conn, listener):
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass
        with camera_stream_condition:
            camera_stream_state.update({
                "running": False,
                "thread": None,
                "listener_socket": None,
                "client_socket": None,
            })
            camera_stream_condition.notify_all()


def _camera_start_stream():
    """Start the Sauron preview subscriber without any TakePicture fallback."""
    with camera_stream_condition:
        current_thread = camera_stream_state.get("thread")
        if (
            camera_stream_state.get("running")
            and current_thread is not None
            and current_thread.is_alive()
        ):
            return _camera_stream_public_state()
        old_stop = camera_stream_state.get("stop_event")
        if old_stop is not None:
            old_stop.set()
        stop_event = threading.Event()
        thread = threading.Thread(
            target=_camera_stream_loop,
            args=(stop_event,),
            name=f"alpha-silent-preview-{PORT}",
            daemon=True,
        )
        camera_stream_state.update({
            "running": True,
            "thread": thread,
            "stop_event": stop_event,
            "listener_socket": None,
            "client_socket": None,
            "jpeg": None,
            "sequence": 0,
            "updated_at": 0.0,
            "updated_monotonic": 0.0,
            "effective_fps": 0.0,
            "last_error": None,
        })
        thread.start()
        camera_stream_condition.notify_all()
    return _camera_stream_public_state()


def _camera_stop_stream():
    with camera_stream_condition:
        stop_event = camera_stream_state.get("stop_event")
        listener = camera_stream_state.get("listener_socket")
        conn = camera_stream_state.get("client_socket")
        if stop_event is not None:
            stop_event.set()
        for sock in (conn, listener):
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except Exception:
                    pass
                try:
                    sock.close()
                except Exception:
                    pass
        camera_stream_state.update({
            "running": False,
            "listener_socket": None,
            "client_socket": None,
            "jpeg": None,
            "updated_at": 0.0,
            "updated_monotonic": 0.0,
            "effective_fps": 0.0,
        })
        camera_stream_condition.notify_all()
    return _camera_stream_public_state()


def _camera_wait_for_frame(after_sequence: int = -1, timeout: float = 5.0):
    deadline = time.monotonic() + max(0.1, timeout)
    with camera_stream_condition:
        while True:
            sequence = int(camera_stream_state.get("sequence") or 0)
            jpeg = camera_stream_state.get("jpeg")
            if jpeg and sequence != after_sequence:
                return sequence, bytes(jpeg)
            if not camera_stream_state.get("running"):
                return sequence, None
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return sequence, None
            camera_stream_condition.wait(min(remaining, 1.0))


def _camera_status():
    with lock:
        connected = bool(state.get("connected"))
    stream = _camera_stream_public_state()
    has_frame = bool(stream.get("has_frame"))
    running = bool(stream.get("running"))
    frame_age_ms = stream.get("frame_age_ms")
    frame_fresh = bool(
        has_frame
        and frame_age_ms is not None
        and int(frame_age_ms) <= 15000
    )
    ready = bool(connected and running and frame_fresh)
    if not connected:
        camera_state = "offline"
        message = "Chưa có Alpha Mini kết nối."
    elif ready:
        camera_state = "live-frame"
        message = "Đang nhận frame camera thật đã được xác minh từ Alpha Mini."
    elif running:
        camera_state = "waiting-first-frame"
        message = stream.get("last_error") or "Đang chờ frame camera thật đầu tiên từ Alpha Mini."
    else:
        camera_state = "idle"
        message = "Camera chưa chạy."
    return {
        "ok": True,
        "connected": connected,
        "state": camera_state,
        "stream_ready": ready,
        "stream_available": ready,
        "transport": "mjpeg",
        "stream_type": "mjpeg",
        "stream_url": "/api/camera/mjpeg" if ready else None,
        "continuous_camera": running,
        "source_mode": "sauron-template-preview",
        "true_live_ready": ready,
        "request_command": None,
        "take_picture_disabled": True,
        "frame_stream": stream,
        "message": message,
    }


def _require_connected_robot():
    with lock:
        connected = bool(state.get("connected"))
        device = dict(state.get("device") or {})
    if not connected:
        raise RuntimeError("Robot chưa kết nối qua LAN SDK")
    return device


def _protobuf_field(message, name, default=None):
    if message is None:
        return default
    try:
        return getattr(message, name)
    except Exception:
        return default


def _unwrap_sdk_result(value):
    """Normalize BaseApi.execute() return values.

    Response-waiting SDK APIs return (MiniApiResultType, protobuf_response),
    while no-ack APIs return bool. Keep the status name for useful errors.
    """
    if isinstance(value, tuple) and len(value) >= 2:
        status, payload = value[0], value[1]
        return str(getattr(status, "name", status)), payload
    return "sent", value


def _normalize_robot_language(raw_language):
    """Map firmware/cloud language payloads to the SDK RobotLanguage enum names."""
    raw = str(raw_language or "").strip()
    if raw in {"en_US", "ru_RU"}:
        return raw, raw
    language_name = ""
    try:
        payload = json.loads(raw)
        rows = (((payload or {}).get("data") or {}).get("result") or []) if isinstance(payload, dict) else []
        if rows and isinstance(rows[0], dict):
            language_name = str(rows[0].get("languageName") or rows[0].get("asrModel") or "").strip().lower()
    except Exception:
        language_name = raw.lower()
    if language_name.startswith("ru"):
        return "ru_RU", raw
    if language_name.startswith("en"):
        return "en_US", raw
    return raw, raw


def get_robot_language():
    """Read the active Alpha Mini language model through SDK command 40."""
    _require_connected_robot()
    from mini.apis.api_config import GetRobotLanguage
    with settings_lock:
        raw_result = run(GetRobotLanguage(True).execute(), timeout=15)
    sdk_status, response = _unwrap_sdk_result(raw_result)
    if response is None:
        if sdk_status != "timeout":
            with lock:
                state["connected"] = False
                state["last_error"] = f"Speech recognition transport failed ({sdk_status})"
                state["last_seen"] = time.time()
            _invalidate_runtime_caches()
        return {
            "ok": False,
            "language": "",
            "sdk_status": sdk_status,
            "supported_languages": ["en_US", "ru_RU"],
            "error": f"Robot không trả về trạng thái ngôn ngữ ({sdk_status})",
        }
    ok = sdk_status == "Success" and bool(_protobuf_field(response, "isSuccess", False))
    raw_language = str(_protobuf_field(response, "language", "") or "")
    language, raw_language = _normalize_robot_language(raw_language)
    return {
        "ok": ok,
        "language": language,
        "raw_language": raw_language,
        "result_code": int(_protobuf_field(response, "resultCode", 0) or 0),
        "sdk_status": sdk_status,
        "supported_languages": ["en_US", "ru_RU"],
        "error": None if ok else f"Robot báo lỗi khi đọc ngôn ngữ ({sdk_status})",
    }


def set_robot_language(language: str):
    """Switch the robot language model. SDK 1.2.0 exposes en_US and ru_RU."""
    _require_connected_robot()
    from mini.apis.api_config import RobotLanguage, SetRobotLanguage
    language = str(language or "").strip()
    try:
        selected = RobotLanguage[language]
    except KeyError as exc:
        raise ValueError("Ngôn ngữ không được SDK hỗ trợ. Hiện hỗ trợ: en_US, ru_RU") from exc
    with settings_lock:
        raw_result = run(SetRobotLanguage(True, selected).execute(), timeout=180)
    sdk_status, response = _unwrap_sdk_result(raw_result)
    if response is None:
        return {
            "ok": False,
            "language": language,
            "sdk_status": sdk_status,
            "supported_languages": ["en_US", "ru_RU"],
            "error": f"Robot không trả về kết quả đổi ngôn ngữ ({sdk_status})",
        }
    response_ok = bool(_protobuf_field(response, "isSuccess", False))
    state_value = int(_protobuf_field(response, "state", -1) or 0)
    state_name = {0: "FAIL", 1: "DOWNLOAD", 2: "SUCCESS"}.get(state_value, str(state_value))
    ok = sdk_status == "Success" and response_ok and state_value != 0
    return {
        "ok": ok,
        "language": language,
        "result_code": int(_protobuf_field(response, "resultCode", 0) or 0),
        "progress": int(_protobuf_field(response, "progress", 0) or 0),
        "total": int(_protobuf_field(response, "total", 0) or 0),
        "state": state_name,
        "sdk_status": sdk_status,
        "supported_languages": ["en_US", "ru_RU"],
        "error": None if ok else f"Robot báo lỗi khi đổi ngôn ngữ ({sdk_status}, state={state_name})",
    }


async def _recognise_robot_speech_async(time_limit_ms: int, asr_text: str = ""):
    """Register cmd=35 listener first, then start ASR without waiting for an ACK."""
    from mini.apis import base_api
    from mini.apis.api_observe import ObserveSpeechRecognise, _StopSpeechRecognise
    from mini.apis.api_sence import StartSpeechRecognise
    from mini.apis.cmdid import _PCProgramCmdId

    loop = asyncio.get_running_loop()
    done = asyncio.Event()
    holder = {}
    observer = ObserveSpeechRecognise()

    def on_result(response):
        holder["response"] = response
        loop.call_soon_threadsafe(done.set)

    observer.set_handler(on_result)
    cmd_id = _PCProgramCmdId.SPEECH_RECOGNISE.value
    base_api.socket.register_msg_handler(cmd=cmd_id, handler=observer)
    try:
        sent = await StartSpeechRecognise(False, time_limit=time_limit_ms, asr_text=asr_text).execute()
        if not sent:
            return None, "send_failed"
        try:
            await asyncio.wait_for(done.wait(), timeout=max(4.0, time_limit_ms / 1000.0 + 2.0))
        except asyncio.TimeoutError:
            return None, "timeout"
        return holder.get("response"), "Success"
    finally:
        try:
            base_api.socket.unregister_msg_handler(cmd=cmd_id, handler=observer)
        except Exception:
            pass
        try:
            await _StopSpeechRecognise().execute()
        except Exception:
            pass


class _BatteryCallbackHandler(BaseHTTPRequestHandler):
    # Shared robot->PC callback listener for battery JSON and camera JPEG data.
    def do_POST(self):
        path = urlparse(self.path).path
        if path.startswith("/camera/"):
            token = path.rsplit("/", 1)[-1]
            try:
                length = int(self.headers.get("Content-Length", "0") or 0)
            except Exception:
                length = 0
            if length <= 0 or length > 8 * 1024 * 1024:
                self.send_response(413)
                self.end_headers()
                return
            data = self.rfile.read(length)
            with camera_callback_lock:
                waiter = camera_callback_waiters.get(token)
                expected_ip = str((waiter or {}).get("expected_ip") or "")
                remote_ip = str(self.client_address[0] or "")
                if waiter is not None and (not expected_ip or remote_ip == expected_ip):
                    waiter["data"] = data
                    waiter["content_type"] = str(self.headers.get("Content-Type") or "")
                    waiter["event"].set()
                else:
                    waiter = None
            self.send_response(200 if waiter is not None else 403)
            self.end_headers()
            self.wfile.write(b"OK" if waiter is not None else b"REJECTED")
            return

        if not (path.startswith("/battery/") or path.startswith("/volume/")):
            self.send_response(404)
            self.end_headers()
            return
        token = path.rsplit("/", 1)[-1]
        try:
            length = min(int(self.headers.get("Content-Length", "0") or 0), 65536)
            payload = json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            self.send_response(400)
            self.end_headers()
            return
        with battery_callback_lock:
            waiter = battery_callback_waiters.get(token)
            expected_ip = str((waiter or {}).get("expected_ip") or "")
            if waiter is not None and (not expected_ip or str(self.client_address[0]) == expected_ip):
                waiter["data"] = payload
                waiter["event"].set()
            else:
                waiter = None
        self.send_response(200 if waiter is not None else 403)
        self.end_headers()
        self.wfile.write(b"OK" if waiter is not None else b"UNKNOWN")

    def log_message(self, fmt, *args):
        return


def _start_battery_callback_server():
    global battery_callback_server, battery_callback_port
    if battery_callback_server is not None:
        return battery_callback_port
    try:
        server = ThreadingHTTPServer(("0.0.0.0", BATTERY_CALLBACK_PORT), _BatteryCallbackHandler)
    except OSError:
        server = ThreadingHTTPServer(("0.0.0.0", 0), _BatteryCallbackHandler)
    server.daemon_threads = True
    battery_callback_server = server
    battery_callback_port = int(server.server_address[1])
    threading.Thread(target=server.serve_forever, daemon=True, name=f"alpha-battery-callback-{PORT}").start()
    log.info("Battery callback listening 0.0.0.0:%s for worker %s", battery_callback_port, PORT)
    return battery_callback_port


def _local_ip_for_robot(address: str) -> str:
    if ALPHA_PC_LAN_IP:
        return ALPHA_PC_LAN_IP
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect((address, ALPHA_SDK_TCP_PORT))
        ip = str(sock.getsockname()[0] or "").strip()
        if ip and not ip.startswith("127."):
            return ip
    finally:
        sock.close()
    raise RuntimeError("Could not determine PC LAN IP for battery callback")


def _battery_probe_script(callback_url: str) -> bytes:
    lines = [
        "import glob, os, json, urllib.request, subprocess, re",
        "result={'source':'robot-sysfs-8801','readings':[],'errors':[],'status':None}",
        "for p in glob.glob('/sys/class/power_supply/*/capacity'):",
        "    try:",
        "        raw=open(p,'r').read().strip(); v=int(raw)",
        "        if 0 <= v <= 100: result['readings'].append({'path':p,'name':os.path.basename(os.path.dirname(p)),'value':v})",
        "    except Exception as e: result['errors'].append(str(e))",
        "try: result['status']=open('/sys/class/power_supply/battery/status','r').read().strip()",
        "except Exception as e: result['errors'].append('status:'+str(e))",
        "if not result['readings']:",
        "    try:",
        "        out=subprocess.check_output(['dumpsys','battery']).decode('utf-8','ignore')",
        "        m=re.search(r'level:\\s*(\\d+)',out)",
        "        if m: result['readings'].append({'path':'dumpsys battery','name':'battery','value':int(m.group(1))})",
        "    except Exception as e: result['errors'].append('dumpsys:'+str(e))",
        "data=json.dumps(result).encode('utf-8')",
        "req=urllib.request.Request(" + repr(callback_url) + ",data=data,headers={'Content-Type':'application/json'},method='POST')",
        "urllib.request.urlopen(req,timeout=8).read()",
    ]
    return ("\n".join(lines) + "\n").encode("utf-8")


async def _pypi_script_command_async(address: str, cmd: int, filename: str, content: bytes | None, timeout: float):
    import websockets
    from mini.channels import msg_utils
    from mini.pb2.pccodemao_message_pb2 import Message
    from mini.tool.pb2.PyPi_UploadScript_pb2 import UploadScript, UploadScriptResponse

    request = UploadScript()
    request.fileName = filename
    if content is not None:
        request.content = content
    request.createTime = int(time.time() * 1000)
    send_serial = int(time.time() * 1000000) & 0x7FFFFFFF
    frame = msg_utils.build_request_msg(cmd, send_serial=send_serial, request=request)
    async with websockets.connect(f"ws://{address}:8801", max_size=4 * 1024 * 1024) as ws:
        await ws.send(msg_utils.base64_encode(frame.SerializeToString()))
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            remaining = max(0.1, deadline - asyncio.get_running_loop().time())
            raw = await asyncio.wait_for(ws.recv(), remaining)
            message = Message()
            message.ParseFromString(msg_utils.base64_decode(raw))
            if int(message.header.command) != int(cmd):
                continue
            response = UploadScriptResponse()
            response.ParseFromString(message.bodyData)
            if int(response.resultCode) != 0:
                raise RuntimeError(f"Robot Python cmd {cmd} failed: {response.resultCode} {response.message}")
            return str(response.message or "")
    raise TimeoutError(f"Robot Python cmd {cmd} timed out")


def _pypi_script_command(address: str, cmd: int, filename: str, content: bytes | None = None, timeout: float = 10.0):
    # Run on the request thread, isolated from the stateful SDK event loop on port 8800.
    return asyncio.run(_pypi_script_command_async(address, cmd, filename, content, timeout))


def _read_battery_via_robot_python(timeout: float = BATTERY_PROBE_TIMEOUT):
    _require_connected_robot()
    with lock:
        device = dict(state.get("device") or {})
    address = str(device.get("address") or "").strip()
    if not address:
        raise RuntimeError("Connected robot IP is unavailable")
    callback_port = _start_battery_callback_server()
    callback_ip = _local_ip_for_robot(address)
    token = os.urandom(16).hex()
    waiter = {"event": threading.Event(), "data": None}
    with battery_callback_lock:
        battery_callback_waiters[token] = waiter
    callback_url = f"http://{callback_ip}:{callback_port}/battery/{token}"
    filename = "alphamini_battery_probe.py"
    try:
        _pypi_script_command(address, 8, filename, _battery_probe_script(callback_url), timeout=min(10.0, timeout))
        _pypi_script_command(address, 10, filename, None, timeout=min(10.0, timeout))
        if not waiter["event"].wait(timeout):
            raise TimeoutError(f"Robot battery callback timed out after {timeout}s")
        payload = waiter.get("data") or {}
        readings = list(payload.get("readings") or [])
        valid = []
        for item in readings:
            try:
                value = int(item.get("value", -1))
            except Exception:
                continue
            if 0 <= value <= 100:
                valid.append((item, value))
        preferred = next(((item, value) for item, value in valid if str(item.get("name", "")).lower() == "battery"), None)
        if preferred is None and valid:
            preferred = valid[0]
        if preferred is None:
            raise RuntimeError(f"Robot returned no valid battery capacity: {payload}")
        item, level = preferred
        status_text = str(payload.get("status") or "").strip() or None
        now = time.time()
        with lock:
            state["battery"] = level
            state["battery_status"] = status_text
            state["battery_updated_at"] = now
            state["battery_source"] = "robot-sysfs-8801"
        return {"level": level, "status": status_text, "source": "robot-sysfs-8801", "path": item.get("path"), "readings": readings, "updated_at": now}
    finally:
        with battery_callback_lock:
            battery_callback_waiters.pop(token, None)



volume_probe_lock = threading.Lock()
VOLUME_CACHE_TTL = max(1.0, float(os.getenv("ALPHA_VOLUME_CACHE_TTL", "2.0")))
volume_probe_registration = {"address": None, "token": None, "callback_port": None, "callback_ip": None}


def read_robot_volume(force: bool = False, timeout: float = 14.0) -> dict:
    """Read real Android media-stream volume from the connected robot.

    Never substitute a remembered slider value for a real measurement.
    """
    from robot_volume_probe import make_probe_script, normalized_status
    with lock:
        if not state.get("connected"):
            raise RuntimeError("Robot chưa kết nối")
        updated = float(state.get("volume_updated_at") or 0)
        if not force and state.get("volume_verified") and time.time() - updated < VOLUME_CACHE_TTL:
            return {
                "ok": True, "volume": state["volume"], "raw_volume": state["volume_raw"],
                "min_volume": state["volume_min"], "max_volume": state["volume_max"],
                "volume_source": state["volume_source"], "volume_updated_at": updated,
                "volume_verified": True, "cached": True,
            }
    with volume_probe_lock:
        # Multiple web clients may request a refresh simultaneously; the
        # second client should reuse the first client's just-verified sample.
        with lock:
            if not state.get("connected"):
                raise RuntimeError("Robot đã ngắt kết nối")
            updated = float(state.get("volume_updated_at") or 0)
            if not force and state.get("volume_verified") and time.time() - updated < VOLUME_CACHE_TTL:
                return {
                    "ok": True, "volume": state["volume"], "raw_volume": state["volume_raw"],
                    "min_volume": state["volume_min"], "max_volume": state["volume_max"],
                    "volume_source": state["volume_source"], "volume_updated_at": updated,
                    "volume_verified": True, "cached": True,
                }
            device = dict(state.get("device") or {})
        address = str(device.get("address") or "").strip()
        if not address:
            raise RuntimeError("Robot IP unavailable")
        callback_port = _start_battery_callback_server()
        callback_ip = _local_ip_for_robot(address)
        # Reuse the read-only Python probe on robot storage. Uploading it for
        # every ~3s refresh would need two WebSocket exchanges per sample.
        registered = (
            volume_probe_registration.get("address") == address
            and volume_probe_registration.get("callback_ip") == callback_ip
            and volume_probe_registration.get("callback_port") == callback_port
        )
        token = volume_probe_registration["token"] if registered else os.urandom(16).hex()
        waiter = {"event": threading.Event(), "data": None, "expected_ip": address}
        with battery_callback_lock:
            battery_callback_waiters[token] = waiter
        try:
            callback_url = f"http://{callback_ip}:{callback_port}/volume/{token}"
            filename = "alphamini_volume_readonly_probe.py"
            if not registered:
                _pypi_script_command(address, 8, filename, make_probe_script(callback_url), timeout=8)
                volume_probe_registration.update(
                    {"address": address, "token": token, "callback_port": callback_port,
                     "callback_ip": callback_ip}
                )
            _pypi_script_command(address, 10, filename, None, timeout=8)
            if not waiter["event"].wait(timeout):
                raise TimeoutError("No Android STREAM_MUSIC reading received from robot")
            parsed = normalized_status(waiter.get("data") or {})
            now = time.time()
            with lock:
                active_ip = str((state.get("device") or {}).get("address") or "")
                if not state.get("connected") or active_ip != address:
                    raise RuntimeError("Robot changed/disconnected during volume read")
                state["volume"] = parsed["volume"]
                state["volume_raw"] = parsed["raw_volume"]
                state["volume_min"] = parsed["min_volume"]
                state["volume_max"] = parsed["max_volume"]
                state["volume_source"] = parsed["volume_source"]
                state["volume_verified"] = True
                state["volume_updated_at"] = now
            return {"ok": True, **parsed, "volume_updated_at": now, "volume_verified": True,
                    "cached": False}
        except Exception:
            # Script can be removed after a firmware reboot / SDK reconnect.
            # Force a safe re-upload on the next request; never invent a value.
            volume_probe_registration.update(
                {"address": None, "token": None, "callback_port": None, "callback_ip": None}
            )
            raise
        finally:
            with battery_callback_lock:
                battery_callback_waiters.pop(token, None)


def read_battery(timeout=12.0):
    """Return real Android battery capacity through port 8801, with a short live cache."""
    with lock:
        cached = state.get("battery")
        updated = float(state.get("battery_updated_at") or 0)
        cached_status = state.get("battery_status")
        cached_source = state.get("battery_source")
    if cached is not None and 0 <= int(cached) <= 100 and time.time() - updated <= BATTERY_CACHE_TTL:
        return {"level": int(cached), "status": cached_status, "source": cached_source or "robot-sysfs-8801-cache", "updated_at": updated, "cached": True}
    return _read_battery_via_robot_python(timeout=max(3.0, float(timeout)))



def recognise_robot_speech(
    time_limit_ms: int = 5000,
    asr_text: str = "",
    stop_tts_before: bool = True,
):
    """Use the robot microphone + on-robot ASR and return recognised text.

    This does not expose or store the raw microphone audio. The SDK command
    records from the robot mic for a bounded interval and returns ASR text.
    """
    _require_connected_robot()
    time_limit_ms = max(1000, min(int(time_limit_ms), 60000))
    asr_text = str(asr_text or "").strip()[:120]
    with speech_lock:
        # Command recognition may also use asrText phrase bias. TTS handling
        # is therefore explicit instead of inferred from asr_text.
        if stop_tts_before:
            try:
                run(sdk.stop_tts(), timeout=5)
            except Exception:
                pass
        response, sdk_status = run(
            _recognise_robot_speech_async(time_limit_ms, asr_text=asr_text),
            timeout=max(20, time_limit_ms / 1000.0 + 15),
        )
    if response is None:
        return {
            "ok": False,
            "text": "",
            "sdk_status": sdk_status,
            "time_limit_ms": time_limit_ms,
            "raw_audio_available": False,
            "error": "Không nhận được kết quả giọng nói từ robot" if sdk_status == "timeout" else f"Không khởi động được nhận dạng giọng nói ({sdk_status})",
        }
    ok = bool(_protobuf_field(response, "isSuccess", False))
    text = str(_protobuf_field(response, "text", "") or "").strip()
    result_code = int(_protobuf_field(response, "resultCode", 0) or 0)
    return {
        "ok": ok,
        "text": text,
        "result_code": result_code,
        "sdk_status": sdk_status,
        "time_limit_ms": time_limit_ms,
        "raw_audio_available": False,
        "error": None if ok else f"Nhận dạng giọng nói thất bại (code={result_code})",
    }


def record_robot_audio_probe(time_limit_ms: int = 2500):
    """Record a bounded microphone clip and return the robot-side PCM file id."""
    _require_connected_robot()
    time_limit_ms = max(1000, min(int(time_limit_ms), 15000))
    from mini.apis.api_sound import RobotAudioStartRecord, RobotAudioStopRecord
    from mini.apis.base_api import MiniApiResultType
    wall_at = time.monotonic()
    with speech_lock:
        start_at = time.monotonic()
        result_type, response = run(
            RobotAudioStartRecord(True, time_limit=time_limit_ms).execute(),
            timeout=max(10, time_limit_ms / 1000.0 + 8),
        )
        start_elapsed = time.monotonic() - start_at
        if result_type != MiniApiResultType.Success or response is None:
            return {"ok": False, "error": "record start failed", "time_limit_ms": time_limit_ms, "start_elapsed": round(start_elapsed, 3)}
        file_id = str(_protobuf_field(response, "id", "") or "").strip()
        ok = bool(_protobuf_field(response, "isSuccess", False))
        result_code = int(_protobuf_field(response, "resultCode", 0) or 0)
        # The SDK can acknowledge START before microphone capture finishes.
        # Stopping immediately after its response produces truncated/empty PCM.
        # Honor the remaining recording window, but do not double-wait when a
        # firmware/SDK version already waits for recording to complete.
        record_wait_seconds = max(0.0, time_limit_ms / 1000.0 - start_elapsed)
        if ok and record_wait_seconds > 0:
            time.sleep(record_wait_seconds)
        stop_at = time.monotonic()
        try:
            run(RobotAudioStopRecord(True).execute(), timeout=4)
        except Exception:
            pass
        stop_elapsed = time.monotonic() - stop_at
    return {
        "ok": ok,
        "id": file_id,
        "result_code": result_code,
        "time_limit_ms": time_limit_ms,
        "start_elapsed": round(start_elapsed, 3),
        "stop_elapsed": round(stop_elapsed, 3),
        "wall_elapsed": round(time.monotonic() - wall_at, 3),
    }



def _asr_service_json(path: str, method: str = "GET", payload: dict | None = None, timeout: float = 5.0) -> dict:
    body = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8") if method != "GET" else None
    req = Request(
        MULTILINGUAL_ASR_URL + path,
        data=body,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    with urlopen(req, timeout=timeout) as response:
        return json.loads(response.read() or b"{}")


def _robot_shell_direct(address: str, command: str, timeout: float = 20.0) -> str:
    from mini import pkg_tool
    from mini.dns.dns_browser import WiFiDevice
    device = WiFiDevice(name="Alpha Mini", address=address, port=8801, s_type="", server="")
    message = pkg_tool._build_run_py_pkg_msg(command, False)
    return str(run(pkg_tool._send_msg0(message, device), timeout=timeout) or "")


def _audio_lan_ip(address):
    health=_asr_service_json("/health",timeout=3)
    if health.get("runtime")!="alphamini-native":
        raise RuntimeError("ASR worker is not the native Base service")
    ip=str(health.get("lan_ip") or "")
    if not ip:
        raise RuntimeError("ASR LAN listener unavailable")
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        sock.connect((address,ALPHA_SDK_TCP_PORT))
        if sock.getsockname()[0]!=ip:
            raise RuntimeError("Robot route and ASR LAN listener do not match")
    return ip

def _push_robot_pcm_to_asr(address: str, file_id: str, token: str) -> None:
    lan_ip=_audio_lan_ip(address)
    path = f"/sdcard/customize/music/{file_id}.pcm"
    ingest_url = f"http://{lan_ip}:8798/ingest/{token}"
    robot_script = f'''import os, urllib.request
path = {path!r}
url = {ingest_url!r}
try:
    with open(path, "rb") as f:
        data = f.read()
    req = urllib.request.Request(url, data=data, headers={{"Content-Type":"application/octet-stream"}}, method="POST")
    urllib.request.urlopen(req, timeout=15).read()
finally:
    try:
        os.remove(path)
    except Exception:
        pass
'''
    encoded = base64.b64encode(robot_script.encode("utf-8")).decode("ascii")
    command = f'python -c "import base64;exec(base64.b64decode(\'{encoded}\'))"'
    _robot_shell_direct(address, command, timeout=25.0)


def recognise_robot_speech_multilingual(
    time_limit_ms: int = 5000, initial_prompt: str = "",
    language: str = "auto", lesson_mode: str = "general", hotwords: str = "",
    wake_only: bool = False,
) -> dict:
    language = str(language or ("en" if wake_only else "auto")).strip().lower()
    if language not in ({"en"} if wake_only else {"auto", "vi", "en"}):
        return {"ok": False, "available": False, "captured": False,
                "error": "Ngôn ngữ nhận dạng không hợp lệ."}
    # Reject invalid teaching profile before microphone capture.
    language = str(language or "auto").strip().lower()
    lesson_mode = str(lesson_mode or "general").strip().lower()
    hotwords = " ".join(str(hotwords or "").split())
    if language not in {"auto", "en", "vi"}:
        raise ValueError("invalid ASR language")
    if lesson_mode not in {"general", "alphabet", "vocabulary"}:
        raise ValueError("invalid ASR lesson mode")
    if len(hotwords) > 240:
        raise ValueError("ASR vocabulary exceeds 240 characters")
    if not MULTILINGUAL_ASR_ENABLED:
        return {"ok": False, "available": False, "captured": False, "error": "multilingual ASR disabled"}
    device = _require_connected_robot()
    address = str(device.get("address") or "").strip()
    if not address:
        return {"ok": False, "available": False, "captured": False, "error": "robot address unavailable"}
    try:
        _audio_lan_ip(address)
    except Exception as exc:
        return {"ok": False, "available": False, "captured": False, "error": str(exc)}
    # Match the actual robot recording limit (15 seconds); the old 8-second
    # cap silently cut long answers even when the UI selected 12 or 15 seconds.
    time_limit_ms = max(2500, min(int(time_limit_ms), 15000))
    prompt = str(initial_prompt or MULTILINGUAL_ASR_PROMPT)[:800]
    started = time.monotonic()
    try:
        prepared = _asr_service_json(
            "/prepare",
            method="POST",
            payload={
                "expected_ip": address,
                "initial_prompt": prompt,
                "wake_only": bool(wake_only),
                "language": language,
                "lesson_mode": lesson_mode,
                "hotwords": hotwords,
            },
            timeout=3.0,
        )
        token = str(prepared.get("token") or "")
        if not prepared.get("ok") or not token:
            return {"ok": False, "available": False, "captured": False, "error": prepared.get("error") or "ASR prepare failed"}
    except Exception as exc:
        return {"ok": False, "available": False, "captured": False, "error": f"ASR service unavailable: {exc}"}
    recorded = record_robot_audio_probe(time_limit_ms)
    file_id = str(recorded.get("id") or "")
    if not recorded.get("ok") or not file_id:
        return {"ok": False, "available": True, "captured": False, "error": recorded.get("error") or "robot recording failed"}
    try:
        _push_robot_pcm_to_asr(address, file_id, token)
    except Exception as exc:
        return {
            "ok": False, "available": True, "captured": True,
            "record_id": file_id, "error": f"audio upload failed: {exc}",
        }
    # A small multilingual CPU model may need longer than ten seconds.
    # /ingest returns 202 immediately; only this result poll waits for decoding.
    deadline = time.monotonic() + MULTILINGUAL_ASR_RESULT_TIMEOUT
    result = {"status": "pending"}
    while time.monotonic() < deadline:
        try:
            result = _asr_service_json(f"/result/{token}", timeout=2.0)
        except Exception as exc:
            result = {"status": "error", "error": str(exc)}
        status = str(result.get("status") or "")
        if status in {"done", "error"}:
            break
        time.sleep(0.1)
    if str(result.get("status") or "") not in {"done", "error"}:
        pending=str(result.get("status") or "")
        result = {"status": "error", "error": "Robot audio did not reach PC" if pending=="waiting_audio" else "ASR decoding timed out"}
    text = str(result.get("text") or "").strip()
    ok = str(result.get("status") or "") == "done"
    if ok and result.get("audio_bytes") and (
        result.get("audio_source") != "robot_mic_pcm"
        or result.get("source_verified") is not True
        or result.get("source_robot_ip") != address
    ):
        return {
            "ok": False, "available": True, "captured": True, "text": "",
            "error": "Nguồn PCM không khớp micro Alpha Mini đang kết nối."
        }
    output = {
        "ok": ok, "available": True, "captured": True,
        "text": text, "source": "faster-whisper",
        "language": result.get("language") or "",
        "language_probability": result.get("language_probability") or 0.0,
        "requested_language": language,
        "lesson_mode": lesson_mode,
        "transcribe_seconds": result.get("transcribe_seconds") or 0.0,
        "audio_bytes": result.get("audio_bytes") or 0,
        "audio_source": result.get("audio_source") or "",
        "source_robot_ip": result.get("source_robot_ip") or "",
        "source_verified": result.get("source_verified") is True,
        "voice_stats": result.get("voice_stats") or {},
        "rejected_reason": result.get("rejected_reason") or None,
        "record_id": file_id,
        "record_seconds": recorded.get("wall_elapsed") or 0.0,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "error": result.get("error"),
    }
    log.info(
        "Multilingual ASR address=%s lang=%s chars=%d elapsed=%.2fs",
        address, output["language"], len(text), output["elapsed_seconds"],
    )
    return output


def stop_robot_speech_recognition():
    _require_connected_robot()
    from mini.apis.api_observe import _StopSpeechRecognise
    # Do not take speech_lock here: Stop must be able to preempt an in-flight
    # recognition request that is currently waiting for the robot response.
    result = run(_StopSpeechRecognise().execute(), timeout=8)
    return {"ok": bool(result)}


ACTION_EXPLICIT_NAMES = {
    "act_cute_avatar": "Dễ thương",
    "air_kiss_avatar": "Hôn gió",
    "balance": "Giữ thăng bằng",
    "boc_goodbye": "Tạm biệt",
    "boc_welcome": "Chào mừng",
    "bow_avatar": "Cúi chào",
    "gongxi": "Chúc mừng",
    "handshake_avatar": "Bắt tay",
    "hug_avatar": "Ôm",
    "move_forward_avatar": "Đi về phía trước",
    "rap": "Rap",
    "say_hello_avatar": "Vẫy chào",
    "stand_up": "Đứng dậy",
    "turn_left_avatar": "Quay trái",
    "turn_right_avatar": "Quay phải",
}

ACTION_CATEGORY_LABELS = {
    "popular": "Phổ biến",
    "social": "Giao tiếp",
    "dance": "Nhảy / biểu diễn",
    "movement": "Di chuyển",
    "expression": "Biểu cảm",
    "photo": "Tạo dáng chụp ảnh",
    "speaking": "Cử chỉ khi nói",
    "head": "Đầu / cổ",
    "posture": "Tư thế",
    "random": "Cử chỉ ngẫu nhiên",
    "surveillance": "Giám sát",
    "legacy": "Chưa định danh",
    "technical": "Hệ thống / kỹ thuật",
    "other": "Khác",
}

ACTION_CATEGORY_ORDER = {
    "popular": 0,
    "social": 10,
    "dance": 20,
    "movement": 30,
    "expression": 40,
    "photo": 50,
    "speaking": 60,
    "head": 70,
    "posture": 80,
    "random": 90,
    "surveillance": 100,
    "legacy": 110,
    "technical": 120,
    "other": 130,
}


def _action_suffix(raw: str, prefix: str) -> str:
    suffix = raw[len(prefix):].strip("_-")
    suffix = re.sub(r"(?i)en$", "", suffix)
    suffix = suffix.replace("_", ".")
    suffix = re.sub(r"^0+(?=\d)", "", suffix)
    return suffix or "1"


def _usable_robot_action_label(value: str, action_id: str) -> bool:
    value = str(value or "").strip()
    if not value or value == action_id:
        return False
    if set(value) <= {"?", " ", "\uFFFD"}:
        return False
    # Robot action IDs are technical identifiers, not operator-friendly labels.
    if re.fullmatch(r"[A-Za-z0-9_.-]+", value) and ("_" in value or re.search(r"\d", value)):
        return False
    return True


def _action_metadata(action_id: str, robot_label: str = "") -> dict:
    raw = str(action_id or "").strip()
    lower = raw.casefold()
    category = "other"
    technical = False

    if raw in ACTION_EXPLICIT_NAMES:
        display_name = ACTION_EXPLICIT_NAMES[raw]
        if raw in {"move_forward_avatar", "turn_left_avatar", "turn_right_avatar", "stand_up", "balance"}:
            category = "movement"
        elif raw == "rap":
            category = "dance"
        else:
            category = "social"
    elif "taphead" in lower:
        display_name = "Phản ứng chạm đầu"
        category = "expression"
    elif lower.startswith("dance_"):
        display_name = f"Điệu nhảy {_action_suffix(raw, raw[:6])}"
        category = "dance"
    elif lower.startswith("drive_"):
        display_name = f"Di chuyển {_action_suffix(raw, raw[:6])}"
        category = "movement"
    elif lower.startswith("face_") or "_face_" in lower:
        token = re.split(r"(?i)face", raw, maxsplit=1)[-1].strip("_-") or raw
        display_name = f"Biểu cảm {token.replace('_', '.').upper()}"
        category = "expression"
    elif lower.startswith("photograph_"):
        display_name = f"Tạo dáng chụp ảnh {_action_suffix(raw, raw[:11])}"
        category = "photo"
    elif lower.startswith("speakingact"):
        number = re.sub(r"\D+", "", raw) or "1"
        display_name = f"Cử chỉ khi nói {int(number)}"
        category = "speaking"
    elif lower.startswith("w_head_"):
        display_name = f"Cử động đầu {_action_suffix(raw, raw[:7])}"
        category = "head"
    elif lower.startswith("w_stand_"):
        display_name = f"Tư thế đứng {_action_suffix(raw, raw[:8])}"
        category = "posture"
    elif lower.startswith("random_short"):
        suffix = raw[len("random_short"):].strip("_-").replace("_", ".") or "1"
        display_name = f"Cử chỉ ngẫu nhiên {suffix}"
        category = "random"
    elif lower.startswith("surveillance_"):
        display_name = f"Giám sát {_action_suffix(raw, raw[:13])}"
        category = "surveillance"
    elif lower.startswith("reboot_"):
        display_name = f"Khởi động lại · mẫu {_action_suffix(raw, raw[:7])}"
        category = "technical"
        technical = True
    elif lower.startswith("sleepmode_"):
        display_name = f"Chế độ ngủ {_action_suffix(raw, raw[:10])}"
        category = "technical"
        technical = True
    elif lower.startswith("streaming_media_"):
        display_name = f"Streaming media {_action_suffix(raw, raw[:16])}"
        category = "technical"
        technical = True
    elif lower.startswith("standbysquat_"):
        display_name = f"Tư thế chờ ngồi xổm {_action_suffix(raw, raw[:13])}"
        category = "technical"
        technical = True
    elif lower in {"aging", "current", "jointcheck"}:
        display_name = {
            "aging": "Kiểm tra độ bền",
            "current": "Kiểm tra dòng điện",
            "jointcheck": "Kiểm tra khớp",
        }[lower]
        category = "technical"
        technical = True
    elif re.fullmatch(r"\d[\w_-]*", raw) or lower.startswith("action_"):
        pretty = raw.replace("_", " · ")
        display_name = f"Hành động {pretty}"
        category = "legacy"
    elif _usable_robot_action_label(robot_label, raw):
        display_name = robot_label
        category = "other"
    else:
        display_name = raw.replace("_", " ").strip().title() or "Hành động"

    return {
        "display_name": display_name,
        "category_key": category,
        "category": ACTION_CATEGORY_LABELS[category],
        "category_order": ACTION_CATEGORY_ORDER[category],
        "technical": technical,
    }


def _action_to_dict(action):
    if isinstance(action, str):
        action_id = action.strip()
        return {
            "id": action_id,
            "name": action_id,
            "en_name": "",
            "cn_name": "",
            "type": 0,
            **_action_metadata(action_id),
        }
    action_id = str(getattr(action, "id", "") or "").strip()
    en_name = str(getattr(action, "enName", "") or "").strip()
    cn_name = str(getattr(action, "cnName", "") or "").strip()
    robot_label = en_name if _usable_robot_action_label(en_name, action_id) else cn_name
    # Keep name as the raw command identifier so existing play_action calls remain valid.
    name = action_id or en_name or cn_name
    return {
        "id": action_id or name,
        "name": name,
        "en_name": en_name,
        "cn_name": cn_name,
        "type": int(getattr(action, "type", 0) or 0),
        **_action_metadata(action_id or name, robot_label),
    }


def get_action_catalog(force=False):
    now = time.monotonic()
    if not force:
        with action_list_lock:
            cached = action_list_cache.get("value")
            if cached is not None and action_list_cache.get("expires_at", 0.0) > now:
                return [dict(item) for item in cached]
    with lock:
        if not state["connected"]:
            raise RuntimeError("Robot chưa kết nối")
    raw_actions = run(sdk.get_action_list(), timeout=8) or []
    actions = []
    seen = set()
    for raw in raw_actions:
        item = _action_to_dict(raw)
        key = (item["id"] or item["name"]).casefold()
        if not key or key in seen:
            continue
        seen.add(key)
        actions.append(item)
    actions.sort(key=lambda item: (
        int(item.get("category_order", 999)),
        str(item.get("display_name") or item.get("name") or "").casefold(),
        str(item.get("id") or "").casefold(),
    ))
    with action_list_lock:
        action_list_cache["value"] = [dict(item) for item in actions]
        action_list_cache["expires_at"] = time.monotonic() + ACTION_LIST_CACHE_TTL
    return actions


def get_audio_catalog():
    """Return built-in/custom audio names exposed by the robot SDK.

    Alpha Mini exposes body actions and local audio as separate resources; some
    mobile-app dances pair the two instead of embedding music in PlayAction.
    """
    with lock:
        if not state["connected"]:
            raise RuntimeError("Robot chưa kết nối")
    from mini.apis.api_sound import FetchAudioList, AudioSearchType
    from mini.apis.base_api import MiniApiResultType

    result = []
    for source, search_type in (
        ("inner", AudioSearchType.INNER),
        ("custom", AudioSearchType.CUSTOM),
    ):
        try:
            result_type, response = run(FetchAudioList(True, search_type).execute(), timeout=12)
        except Exception as exc:
            log.warning("Fetch audio list failed source=%s: %s", source, exc)
            continue
        if result_type != MiniApiResultType.Success or response is None or not getattr(response, "isSuccess", False):
            continue
        for item in list(getattr(response, "audio", []) or []):
            name = str(getattr(item, "name", "") or "").strip()
            suffix = str(getattr(item, "suffix", "") or "").strip()
            if name:
                result.append({"name": name, "suffix": suffix, "source": source})
    result.sort(key=lambda item: (item["source"], item["name"].casefold(), item["suffix"].casefold()))
    return result


def play_local_notification(audio_name: str = "wakeup_1", volume: float = 1.0) -> dict:
    """Play a built-in robot sound without waiting for playback completion."""
    with lock:
        if not state["connected"]:
            raise RuntimeError("Robot chưa kết nối")
    name = str(audio_name or "wakeup_1").strip()[:120] or "wakeup_1"
    try:
        level = max(0.05, min(float(volume), 1.0))
    except (TypeError, ValueError):
        level = 1.0
    from mini.apis.api_sound import PlayAudio, AudioStorageType
    sent = bool(run(
        PlayAudio(False, name, AudioStorageType.PRESET_LOCAL, level).execute(),
        timeout=3,
    ))
    with lock:
        state["last_seen"] = time.time()
        state["last_notification_audio"] = {
            "audio_name": name,
            "volume": level,
            "sent": sent,
            "time": time.time(),
        }
    return {"ok": sent, "audio_name": name, "volume": level, "sent": sent}



def play_listening_audio(url: str, volume: float = 0.75) -> dict:
    """Send a URL-based MP3 to an explicitly connected robot.

    Sending successfully does not prove the robot has played the file.
    """
    with lock:
        if not state["connected"]:
            raise RuntimeError("Robot chưa kết nối")
    parsed = urlparse(url)
    if parsed.scheme != "http" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Invalid listening audio URL")
    level = float(volume)
    if not (0.0 <= level <= 1.0):
        raise ValueError("volume must be between 0 and 1")
    from mini.apis.api_sound import PlayAudio, AudioStorageType
    sent = bool(run(PlayAudio(False, url, AudioStorageType.NET_PUBLIC, level).execute(), timeout=5))
    log.info("Listening audio dispatched: sent=%s host=%s", sent, parsed.hostname)
    return {"ok": sent, "sent": sent, "status": "command_sent" if sent else "send_failed"}


def stop_listening_audio() -> dict:
    """Stop robot audio; SDK StopAllAudio can also interrupt TTS/other music."""
    with lock:
        if not state["connected"]:
            raise RuntimeError("Robot chưa kết nối")
    from mini.apis.api_sound import StopAllAudio
    sent = bool(run(StopAllAudio(False).execute(), timeout=5))
    return {"ok": sent, "sent": sent, "status": "stop_sent" if sent else "stop_failed"}


def _companion_audio_name(action_name: str) -> str | None:
    """Map a robot action to the built-in audio used by the stock dance UI."""
    name = str(action_name or "").strip()
    lower = name.casefold()
    if not lower.startswith("dance_"):
        return None
    # Robot 285 exposes matching PRESET_LOCAL MP3 resources for the dance
    # actions.  One legacy action alias contains an extra zero.
    if lower == "dance_00011en":
        return "dance_0011en"
    # A few firmware action aliases omit the language suffix while the bundled
    # music resource uses the English-suffixed filename.
    if lower == "dance_0006":
        return "dance_0006en"
    return name


def _start_companion_audio(action_name: str) -> bool:
    audio_name = _companion_audio_name(action_name)
    if not audio_name:
        return False
    from mini.apis.api_sound import PlayAudio, AudioStorageType
    try:
        # Long local MP3 tracks don't ACK until playback finishes on this
        # firmware. Waiting for a serial response therefore times out even when
        # the music is actually playing. Send the media command without waiting
        # for completion, but only *after* the motion action has started.
        sent = bool(run(
            PlayAudio(False, audio_name, AudioStorageType.PRESET_LOCAL, 1.0).execute(),
            timeout=3,
        ))
        details = {
            "action_name": str(action_name),
            "audio_name": audio_name,
            "sent": sent,
            "mode": "preset_local_no_ack_after_action",
            "time": time.time(),
        }
        with lock:
            state["last_dance_audio"] = details
        log.info("Companion dance audio action=%s audio=%s sent=%s", action_name, audio_name, sent)
        return sent
    except Exception as exc:
        with lock:
            state["last_dance_audio"] = {
                "action_name": str(action_name),
                "audio_name": audio_name,
                "sent": False,
                "error": str(exc),
                "time": time.time(),
            }
        log.warning("Companion dance audio failed action=%s audio=%s: %s", action_name, audio_name, exc)
        return False


async def _sdk_session_snapshot_async():
    websocket = getattr(sdk, "websocket", None)
    if websocket is None:
        return {"alive": False, "ip": "", "port": 0}
    try:
        alive = bool(websocket.alive)
    except Exception:
        alive = False
    return {
        "alive": alive,
        "ip": str(getattr(websocket, "ip", "") or ""),
        "port": int(getattr(websocket, "port", 0) or 0),
    }


def _sdk_session_snapshot():
    try:
        return run(_sdk_session_snapshot_async(), timeout=2)
    except Exception:
        return {"alive": False, "ip": "", "port": 0}


def _safe_sdk_release(timeout=5):
    try:
        run(sdk.release(), timeout=timeout)
    except Exception as exc:
        log.debug("SDK release ignored: %s", exc)


def _invalidate_runtime_caches():
    # Volume readings belong to one physical Android device/session. Never
    # carry a percent or raw step from a disconnected/previously assigned robot.
    with lock:
        state["volume"] = None
        state["volume_raw"] = None
        state["volume_min"] = None
        state["volume_max"] = None
        state["volume_source"] = None
        state["volume_verified"] = False
        state["volume_updated_at"] = None
    # Previous probe callback token must not survive a robot session switch.
    volume_probe_registration.update(
        {"address": None, "token": None, "callback_port": None, "callback_ip": None}
    )
    with lan_health_lock:
        lan_health_cache["expires_at"] = 0.0
    with discovery_lock:
        discovery_cache["expires_at"] = 0.0
    with action_list_lock:
        action_list_cache["value"] = None
        action_list_cache["expires_at"] = 0.0


def _wait_for_execute_at(payload):
    """Wait until the shared wall-clock deadline used by fleet broadcasts."""
    try:
        execute_at_ms = float(payload.get("execute_at_ms") or 0)
    except (TypeError, ValueError):
        execute_at_ms = 0.0
    if execute_at_ms <= 0:
        return None, None
    while True:
        remaining_ms = execute_at_ms - (time.time() * 1000.0)
        if remaining_ms <= 0:
            break
        if remaining_ms > SYNC_SPIN_MS + 0.5:
            time.sleep(max(0.0, (remaining_ms - SYNC_SPIN_MS) / 1000.0))
        else:
            # A very short spin/yield window reduces process scheduling skew without
            # burning CPU for the full synchronization lead time.
            time.sleep(0)
    dispatch_at_ms = time.time() * 1000.0
    return execute_at_ms, dispatch_at_ms - execute_at_ms


def _command_family(command):
    if command in {"move", "action", "tts"}:
        return command
    if command == "stop_action":
        return "action"
    if command == "stop_tts":
        return "tts"
    return None


def _drop_pending_commands(command_names):
    """Remove stale queued commands from the realtime and serial-action queues."""
    command_names = set(command_names)
    removed = 0
    removed_moves = 0
    with command_queue.mutex:
        queued = list(command_queue.queue)
        kept = [item for item in queued if item[2] not in command_names]
        removed_realtime = len(queued) - len(kept)
        removed_moves = sum(1 for item in queued if item[2] == "move" and item[2] in command_names)
        if removed_realtime:
            command_queue.queue[:] = kept
            heapq.heapify(command_queue.queue)
            command_queue.unfinished_tasks = max(0, command_queue.unfinished_tasks - removed_realtime)
            if command_queue.unfinished_tasks == 0:
                command_queue.all_tasks_done.notify_all()
            command_queue.not_full.notify_all()
        removed += removed_realtime
    if "action" in command_names:
        with action_queue.mutex:
            action_removed = len(action_queue.queue)
            if action_removed:
                action_queue.queue.clear()
                action_queue.unfinished_tasks = max(0, action_queue.unfinished_tasks - action_removed)
                if action_queue.unfinished_tasks == 0:
                    action_queue.all_tasks_done.notify_all()
                action_queue.not_full.notify_all()
                removed += action_removed
    if removed:
        with lock:
            state["dropped_command_count"] += removed
            state["dropped_move_count"] += removed_moves
    return removed


def _cancel_command_families(families):
    """Invalidate queued/in-flight scheduled commands before an interrupt is sent."""
    families = set(families)
    with command_lock:
        for family in families:
            if family in command_generation:
                command_generation[family] += 1
    names = set(families)
    if "action" in families:
        names.add("stop_action")
    if "tts" in families:
        names.add("stop_tts")
    return _drop_pending_commands(names)


def _command_cancelled(command, payload):
    family = _command_family(command)
    if not family:
        return False
    expected = payload.get("_generation")
    if expected is None:
        return False
    with command_lock:
        return int(expected) != int(command_generation.get(family, 0))


def _action_queue_snapshot():
    """Return current + pending action sequence for UI/diagnostics."""
    now = time.perf_counter()
    with action_queue.mutex:
        queued = list(action_queue.queue)
    with lock:
        current = dict(state.get("current_action") or {})
    pending = []
    for seq, payload, received in queued:
        pending.append({
            "sequence": seq,
            "action_name": str(payload.get("action_name") or ""),
            "wait_ms": round(max(0.0, now - received) * 1000, 1),
            "sync_id": payload.get("sync_id"),
        })
    running = None
    if current:
        running = {
            "sequence": current.get("sequence"),
            "action_name": current.get("action_name"),
            "sync_id": current.get("sync_id"),
            "execute_at_ms": current.get("execute_at_ms"),
            "started_at": current.get("started_at"),
            "companion_audio": current.get("companion_audio"),
            "running_ms": round(max(0.0, time.time() - float(current.get("started_at", time.time()))) * 1000, 1),
        }
    return {
        "running": running,
        "pending": pending,
        "pending_count": len(pending),
        "total_count": len(pending) + (1 if running else 0),
    }


def _cancel_running_action_future():
    """Release the serial action worker immediately after a robot-side Stop."""
    with action_runtime_lock:
        future = action_runtime.get("future")
    if future is None or future.done():
        return False
    return bool(future.cancel())


def interrupt_now(*, action=False, tts=False, all_commands=False):
    """Bypass FIFO command execution so Stop can preempt a running action/TTS."""
    families = {"action", "tts", "move"} if all_commands else ({"action"} if action else set()) | ({"tts"} if tts else set())
    dropped = _cancel_command_families(families)
    started = time.perf_counter()

    async def send_interrupts():
        result = {}
        if action or all_commands:
            from mini.apis.api_action import StopAllAction
            from mini.apis.api_sound import StopAllAudio
            result["action"] = bool(await StopAllAction(False).execute())
            # Dance music is launched as a companion local-audio resource, so
            # stopping an action must stop that audio as well.
            result["audio"] = bool(await StopAllAudio(False).execute())
        if tts or all_commands:
            from mini.apis.api_sound import StopPlayTTS
            result["tts"] = bool(await StopPlayTTS(False).execute())
        return result

    result = run(send_interrupts(), timeout=3)
    host_wait_cancelled = _cancel_running_action_future() if (action or all_commands) else False
    ok = bool(result) and all(result.values())
    latency_ms = round((time.perf_counter() - started) * 1000, 2)
    with lock:
        state["interrupt_count"] += 1
        state["last_seen"] = time.time()
        state["last_command"] = {
            "name": "stop_all" if all_commands else ("stop_action" if action else "stop_tts"),
            "interrupt": True,
            "dropped_pending": dropped,
            "host_wait_cancelled": host_wait_cancelled,
            "total_ms": latency_ms,
            "result": ok,
        }
        state["last_command_latency_ms"] = latency_ms
        if ok:
            state["last_error"] = None
    log.info("interrupt action=%s tts=%s all=%s dropped=%s total_ms=%.2f", action, tts, all_commands, dropped, latency_ms)
    return {"ok": ok, "interrupted": True, "dropped_pending": dropped, "host_wait_cancelled": host_wait_cancelled, "latency_ms": latency_ms, "result": result}


def _command_worker():
    while True:
        _priority, seq, command, payload, received = command_queue.get()
        try:
            scheduled_for_ms, schedule_late_ms = _wait_for_execute_at(payload)
            if _command_cancelled(command, payload):
                log.info("Skipping cancelled command=%s sequence=%s", command, seq)
                continue
            started = time.perf_counter()
            with lock:
                state["current_command"] = {
                    "name": command,
                    "sequence": seq,
                    "action_name": payload.get("action_name"),
                    "text": payload.get("text"),
                    "direction": payload.get("direction"),
                    "started_at": time.time(),
                }
            transport_mode = "ack"
            if command == "move":
                direction_name = str(payload.get("direction", "")).upper()
                try:
                    direction = getattr(sdk.MoveRobotDirection, direction_name)
                except AttributeError as exc:
                    raise ValueError(f"Invalid move direction: {direction_name}") from exc
                step = max(1, min(int(payload.get("step", 1)), 3))
                result = False
                if FAST_MOVE:
                    from mini.apis.api_action import MoveRobot
                    transport_mode = "no_ack"
                    result = bool(run(MoveRobot(False, direction, step).execute(), timeout=3))
                    if not result and FAST_MOVE_FALLBACK_ACK:
                        transport_mode = "ack_fallback"
                        log.warning("Fast move send returned false; falling back to ACK mode")
                        result = bool(run(sdk.move(direction, step)))
                else:
                    result = bool(run(sdk.move(direction, step)))
            elif command == "tts":
                if bool(payload.get("reliable")):
                    # Assistant replies favor delivery reliability over the few ms saved by no-ACK mode.
                    transport_mode = "ack"
                    result = bool(run(sdk.play_tts(payload["text"])))
                elif FAST_TTS:
                    from mini.apis.api_sound import StartPlayTTS
                    transport_mode = "no_ack"
                    result = bool(run(StartPlayTTS(False, payload["text"]).execute(), timeout=3))
                    if not result and FAST_TTS_FALLBACK_ACK:
                        transport_mode = "ack_fallback"
                        result = bool(run(sdk.play_tts(payload["text"])))
                else:
                    result = bool(run(sdk.play_tts(payload["text"])))
            elif command == "stop_tts":
                result = bool(run(sdk.stop_tts()))
            elif command == "action":
                action_name = payload["action_name"]
                companion_audio = _start_companion_audio(action_name)
                if companion_audio:
                    transport_mode = "dance_audio+action"
                if SERIAL_ACTIONS:
                    if not companion_audio:
                        transport_mode = "serial_ack"
                    result = bool(run(sdk.play_action(action_name), timeout=ACTION_EXEC_TIMEOUT))
                elif FAST_ACTION:
                    from mini.apis.api_action import PlayAction
                    if not companion_audio:
                        transport_mode = "no_ack"
                    result = bool(run(PlayAction(False, action_name).execute(), timeout=3))
                    if not result and FAST_ACTION_FALLBACK_ACK:
                        transport_mode = "dance_audio+ack_fallback" if companion_audio else "ack_fallback"
                        result = bool(run(sdk.play_action(action_name), timeout=ACTION_EXEC_TIMEOUT))
                else:
                    result = bool(run(sdk.play_action(action_name), timeout=ACTION_EXEC_TIMEOUT))
            elif command == "stop_action":
                result = bool(run(sdk.stop_action()))
            else:
                result = False
            done = time.perf_counter()
            metrics = {
                "name": command,
                "sequence": seq,
                "sync_id": payload.get("sync_id"),
                "scheduled_for_ms": round(scheduled_for_ms, 3) if scheduled_for_ms is not None else None,
                "dispatch_skew_ms": round(schedule_late_ms, 3) if schedule_late_ms is not None else None,
                "received_to_sdk_ms": round((started - received) * 1000, 2),
                "total_ms": round((done - received) * 1000, 2),
                "transport_mode": transport_mode,
                "result": result,
            }
            with lock:
                state["last_command"] = metrics
                state["last_command_latency_ms"] = metrics["total_ms"]
                state["command_count"] += 1
                state["last_seen"] = time.time()
                if result:
                    state["last_error"] = None
            log.info("command=%s mode=%s skew_ms=%s total_ms=%.2f", command, transport_mode,
                     metrics["dispatch_skew_ms"], metrics["total_ms"])
        except Exception as exc:
            with lock:
                state["last_error"] = str(exc)
                state["last_command"] = {"name": command, "sequence": seq, "error": str(exc)}
            log.warning("SDK command %s failed: %s", command, exc)
        finally:
            with lock:
                current = state.get("current_command") or {}
                if current.get("sequence") == seq:
                    state["current_command"] = None
            command_queue.task_done()


def _action_worker():
    """Execute robot actions strictly FIFO without blocking move/TTS dispatch."""
    while True:
        seq, payload, received = action_queue.get()
        try:
            scheduled_for_ms, schedule_late_ms = _wait_for_execute_at(payload)
            if _command_cancelled("action", payload):
                log.info("Skipping cancelled action sequence=%s", seq)
                continue
            started = time.perf_counter()
            started_at = time.time()
            with lock:
                state["current_action"] = {
                    "sequence": seq,
                    "action_name": payload.get("action_name"),
                    "sync_id": payload.get("sync_id"),
                    "execute_at_ms": payload.get("execute_at_ms"),
                    "started_at": started_at,
                }
            action_name = payload["action_name"]
            companion_audio_name = _companion_audio_name(action_name)
            companion_audio = False
            audio_delay_s = max(0.0, float(os.getenv("ALPHA_DANCE_AUDIO_DELAY_MS", "250")) / 1000.0)
            transport_mode = "serial_ack" if SERIAL_ACTIONS else "ack"
            interrupted = False
            if SERIAL_ACTIONS:
                # Important: start the motion request first. On Alpha Mini the
                # action/skill startup can reset the media player, so starting
                # MP3 before play_action makes the audio ACK succeed but the
                # sound is immediately cancelled. Start audio shortly after the
                # action coroutine is live instead.
                future = sdk_executor.submit(sdk.play_action(action_name))
                with action_runtime_lock:
                    action_runtime["future"] = future
                    action_runtime["sequence"] = seq
                if companion_audio_name:
                    if audio_delay_s:
                        time.sleep(audio_delay_s)
                    companion_audio = _start_companion_audio(action_name)
                    transport_mode = "dance_audio+serial_ack" if companion_audio else "dance_audio_failed+serial_ack"
                    with lock:
                        current = state.get("current_action") or {}
                        if current.get("sequence") == seq:
                            current["companion_audio"] = companion_audio_name if companion_audio else None
                            current["companion_audio_ok"] = companion_audio
                try:
                    result = bool(future.result(timeout=ACTION_EXEC_TIMEOUT))
                except concurrent.futures.CancelledError:
                    transport_mode = "dance_audio+serial_interrupted" if companion_audio else "serial_interrupted"
                    interrupted = True
                    result = False
                except concurrent.futures.TimeoutError as exc:
                    future.cancel()
                    raise TimeoutError(f"Action timed out after {ACTION_EXEC_TIMEOUT}s") from exc
                finally:
                    with action_runtime_lock:
                        if action_runtime.get("future") is future:
                            action_runtime["future"] = None
                            action_runtime["sequence"] = None
            elif FAST_ACTION:
                from mini.apis.api_action import PlayAction
                result = bool(run(PlayAction(False, action_name).execute(), timeout=3))
                transport_mode = "no_ack"
                if not result and FAST_ACTION_FALLBACK_ACK:
                    transport_mode = "ack_fallback"
                    result = bool(run(sdk.play_action(action_name), timeout=ACTION_EXEC_TIMEOUT))
                if result and companion_audio_name:
                    if audio_delay_s:
                        time.sleep(audio_delay_s)
                    companion_audio = _start_companion_audio(action_name)
                    transport_mode = "dance_audio+" + transport_mode if companion_audio else "dance_audio_failed+" + transport_mode
            else:
                if companion_audio_name:
                    future = sdk_executor.submit(sdk.play_action(action_name))
                    if audio_delay_s:
                        time.sleep(audio_delay_s)
                    companion_audio = _start_companion_audio(action_name)
                    transport_mode = "dance_audio+ack" if companion_audio else "dance_audio_failed+ack"
                    result = bool(future.result(timeout=ACTION_EXEC_TIMEOUT))
                else:
                    result = bool(run(sdk.play_action(action_name), timeout=ACTION_EXEC_TIMEOUT))
            done = time.perf_counter()
            metrics = {
                "name": "action",
                "action_name": payload.get("action_name"),
                "sequence": seq,
                "sync_id": payload.get("sync_id"),
                "scheduled_for_ms": round(scheduled_for_ms, 3) if scheduled_for_ms is not None else None,
                "dispatch_skew_ms": round(schedule_late_ms, 3) if schedule_late_ms is not None else None,
                "received_to_sdk_ms": round((started - received) * 1000, 2),
                "total_ms": round((done - received) * 1000, 2),
                "transport_mode": transport_mode,
                "companion_audio": _companion_audio_name(action_name) if companion_audio else None,
                "interrupted": interrupted,
                "result": result,
            }
            with lock:
                state["last_command"] = metrics
                state["last_command_latency_ms"] = metrics["total_ms"]
                state["command_count"] += 1
                state["last_seen"] = time.time()
                if result or interrupted:
                    state["last_error"] = None
            log.info("action=%s mode=%s skew_ms=%s total_ms=%.2f", payload.get("action_name"), transport_mode,
                     metrics["dispatch_skew_ms"], metrics["total_ms"])
        except Exception as exc:
            with lock:
                state["last_error"] = str(exc)
                state["last_command"] = {"name": "action", "action_name": payload.get("action_name"), "sequence": seq, "sync_id": payload.get("sync_id"), "error": str(exc), "result": False}
            log.warning("SDK action %s failed: %s", payload.get("action_name"), exc)
        finally:
            with lock:
                current = state.get("current_action") or {}
                if current.get("sequence") == seq:
                    state["current_action"] = None
            action_queue.task_done()


threading.Thread(target=_command_worker, name="alpha-command-worker", daemon=True).start()
threading.Thread(target=_action_worker, name="alpha-action-worker", daemon=True).start()


def enqueue_command(command, payload, priority=20):
    global command_seq
    received = time.perf_counter()
    family = _command_family(command)
    # Movement/TTS use latest-command-wins for responsiveness. Actions are true
    # FIFO: never drop a pending action, because the operator explicitly built a
    # sequence that must finish one item before the next starts.
    dropped = _drop_pending_commands({command}) if command in {"move", "tts"} else 0
    with command_lock:
        command_seq += 1
        seq = command_seq
        generation = command_generation.get(family, 0) if family else None
    payload = dict(payload)
    if generation is not None:
        payload["_generation"] = generation
    if command == "action":
        action_queue.put_nowait((seq, payload, received))
        queue_kind = "action"
        queue_depth = action_queue.qsize()
    else:
        command_queue.put_nowait((priority, seq, command, payload, received))
        queue_kind = "realtime"
        queue_depth = command_queue.qsize()
    return {
        "queued": True,
        "sequence": seq,
        "queue_kind": queue_kind,
        "queue_depth": queue_depth,
        "dropped_stale_moves": dropped,
        "sync_id": payload.get("sync_id"),
        "execute_at_ms": payload.get("execute_at_ms"),
    }


def _check_host(ip, port=0, timeout=0.2):
    if port <= 0:
        return False
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except Exception:
        return False


def _windows_wifi_context():
    """Detect the active physical Windows LAN/Wi-Fi IPv4 subnet.

    Prefer a real Wi-Fi adapter, then any physical Ethernet adapter, and finally
    the Windows default IPv4 route. Virtual WSL/Hyper-V/VPN adapters are ignored.
    """
    cached = _get_cached_windows_net_context()
    if cached:
        return cached

    script = r"""
$items = Get-NetIPConfiguration -ErrorAction SilentlyContinue |
    Where-Object {
        $_.NetAdapter.Status -eq 'Up' -and
        $_.IPv4Address -and
        $_.IPv4Address.IPAddress
    }
$items |
    ForEach-Object {
        $name = [string]$_.NetAdapter.Name
        $desc = [string]$_.NetAdapter.InterfaceDescription
        $ip = $_.IPv4Address | Select-Object -First 1
        $wifi = ($name -match '(?i)wi-?fi|wlan|wireless') -or
                ($desc -match '(?i)wi-?fi|wlan|wireless|802\.11')
        $virtual = ($name -match '(?i)virtual|vEthernet|loopback|wsl|docker|vpn|tun|tap|tailscale|zerotier') -or
                   ($desc -match '(?i)virtual|hyper-v|wsl|docker|vpn|wireguard|openvpn|tailscale|zerotier|loopback')
        # HardwareInterface can be null/incorrect on some Windows builds.
        # A non-virtual, active Wi-Fi adapter with a valid IPv4 address is
        # sufficient evidence of the physical LAN for this worker.
        $physical = (-not $virtual) -and ($wifi -or ($_.NetAdapter.HardwareInterface -eq $true))
        if ($physical) {
            [pscustomobject]@{
                name=$name
                description=$desc
                ipv4=[string]$ip.IPAddress
                prefix=[int]$ip.PrefixLength
                wifi=[bool]$wifi
            } | ConvertTo-Json -Compress
        }
    }
"""

    def parse_context(raw):
        items = []
        for line in raw.splitlines():
            try:
                item = json.loads(line)
                network = ipaddress.ip_network(
                    f"{item['ipv4']}/{int(item['prefix'])}", strict=False
                )
                item["network"] = str(network)
                items.append(item)
            except (ValueError, TypeError, KeyError, json.JSONDecodeError):
                continue
        # Wi-Fi first; otherwise the first physical adapter with IPv4.
        items.sort(key=lambda item: not bool(item.get("wifi")))
        return items[0] if items else None

    try:
        raw = subprocess.check_output(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )
        context = parse_context(raw)
        if context:
            return _remember_windows_net_context(context)
    except (OSError, subprocess.SubprocessError):
        pass

    # Fallback: use the Windows default IPv4 route. This also handles machines
    # where Get-NetIPConfiguration reports the adapter but not HardwareInterface.
    fallback = r"""
$route = Get-NetRoute -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
    Sort-Object RouteMetric |
    Select-Object -First 1
if ($route) {
    $cfg = Get-NetIPConfiguration -InterfaceIndex $route.InterfaceIndex -ErrorAction SilentlyContinue
    if ($cfg -and $cfg.IPv4Address) {
        $ip = $cfg.IPv4Address | Select-Object -First 1
        [pscustomobject]@{
            name=[string]$cfg.NetAdapter.Name
            description=[string]$cfg.NetAdapter.InterfaceDescription
            ipv4=[string]$ip.IPAddress
            prefix=[int]$ip.PrefixLength
            wifi=$true
        } | ConvertTo-Json -Compress
    }
}
"""
    try:
        raw = subprocess.check_output(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", fallback],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )
        context = parse_context(raw)
        if context:
            return _remember_windows_net_context(context)
    except (OSError, subprocess.SubprocessError):
        pass

    # No robot/IP fallback here: discovery must always derive the active LAN
    # from Windows networking state. A configured robot IP is for direct/manual
    # connection only and must never determine the scan subnet.
    return None


def _local_network():
    """Resolve the active LAN subnet without depending on a robot IP."""
    configured = os.getenv("ALPHA_LAN_SUBNET", "").strip()
    if configured:
        try:
            return str(ipaddress.ip_network(configured, strict=False))
        except ValueError:
            log.warning("Invalid ALPHA_LAN_SUBNET=%s; falling back to adapter detection", configured)

    wifi = _windows_wifi_context()
    if wifi and wifi.get("network"):
        return wifi["network"]
    return None


def _mdns_alpha_scan(timeout=None):
    """Discover every Alpha Mini advertised on the physical Windows LAN.

    Alpha Mini firmware advertises a model-specific mDNS service whose SRV port
    can be dynamic. Bind Zeroconf to the real Windows Wi-Fi/Ethernet IPv4 so
    Hyper-V/WSL/VPN adapters cannot swallow multicast responses. Scan all known
    Alpha Mini service variants so multiple EDU/MINI units can coexist.
    """
    with mdns_scan_lock:
        now = time.monotonic()
        cached = mdns_scan_cache.get("value")
        if cached is not None and mdns_scan_cache.get("expires_at", 0.0) > now:
            return [dict(item) for item in cached]

        wifi = _windows_wifi_context()
        local_ip = str((wifi or {}).get("ipv4", "")).strip()
        if not local_ip:
            return []

        try:
            from mini.dns.zeroconf import ServiceBrowser, Zeroconf
        except Exception as exc:
            log.warning("mDNS imports unavailable: %s", exc)
            return []

        found = {}
        found_lock = threading.Lock()

        class Listener:
            def _capture(self, zc, type_, name):
                try:
                    info = zc.get_service_info(type_, name, timeout=1500)
                    if info is None:
                        return
                    address = ""
                    for raw in getattr(info, "addresses", ()) or ():
                        try:
                            if len(raw) == 4:
                                address = socket.inet_ntoa(raw)
                                break
                        except Exception:
                            continue
                    if not address:
                        return
                    port = int(getattr(info, "port", 0) or 0)
                    device = sdk.WiFiDevice(
                        str(name),
                        address,
                        port,
                        str(type_),
                        str(getattr(info, "server", "") or ""),
                    )
                    item = {
                        "name": str(getattr(device, "name", "") or "Alpha Mini"),
                        "address": address,
                        "ip": address,
                        "port": port,
                        "type": str(type_),
                        "server": str(getattr(info, "server", "") or ""),
                        "alpha_mini": True,
                        "discovery_method": ["mdns"],
                    }
                    with found_lock:
                        found[(item["name"], address, port)] = item
                except Exception as exc:
                    log.debug("mDNS service capture failed name=%s: %s", name, exc)

            def add_service(self, zc, type_, name):
                self._capture(zc, type_, name)

            def update_service(self, zc, type_, name):
                self._capture(zc, type_, name)

            def remove_service(self, zc, type_, name):
                return None

        zc = None
        browsers = []
        try:
            zc = Zeroconf(interfaces=[local_ip])
            listener = Listener()
            for service_type in ALPHA_MDNS_SERVICE_TYPES:
                browsers.append(ServiceBrowser(zc, service_type, listener=listener))
            time.sleep(MDNS_SCAN_TIMEOUT if timeout is None else max(0.5, float(timeout)))
        except Exception as exc:
            log.warning("mDNS Alpha Mini scan failed on %s: %s", local_ip, exc)
        finally:
            for browser in browsers:
                try:
                    browser.cancel()
                except Exception:
                    pass
            if zc is not None:
                try:
                    zc.close()
                except Exception:
                    pass

        now_wall = time.time()
        for item in found.values():
            entry = dict(item)
            entry["last_seen"] = now_wall
            key = str(entry.get("name") or f"{entry.get('ip')}:{entry.get('port')}")
            mdns_inventory[key] = entry

        expired = [
            key for key, item in mdns_inventory.items()
            if now_wall - float(item.get("last_seen", 0) or 0) > MDNS_DEVICE_RETENTION
        ]
        for key in expired:
            mdns_inventory.pop(key, None)

        result = []
        for item in mdns_inventory.values():
            row = dict(item)
            age = max(0.0, now_wall - float(row.get("last_seen", now_wall) or now_wall))
            row["age_seconds"] = round(age, 2)
            row["stale"] = age > max(MDNS_RESULT_CACHE_TTL * 2, 10)
            result.append(row)
        result.sort(
            key=lambda item: (item.get("name", ""), tuple(int(p) for p in item["ip"].split("."))),
        )
        mdns_scan_cache["value"] = [dict(item) for item in result]
        mdns_scan_cache["expires_at"] = time.monotonic() + MDNS_RESULT_CACHE_TTL
        log.info(
            "mDNS Alpha Mini scan heard=%s retained=%s fleet=%s",
            len(found), len(result), [(x["name"], x["ip"], x["port"], x.get("stale")) for x in result],
        )
        return result


def _fallback_ip_scan():
    """Fallback LAN candidate discovery when SDK UDP discovery is blocked."""
    found = []
    subnet = _local_network()
    log.info("Fallback LAN scan subnet=%s", subnet)

    candidates = []
    try:
        import subprocess
        arp = subprocess.check_output(["arp", "-a"], text=True, errors="ignore")
        for line in arp.splitlines():
            for item in line.split():
                try:
                    addr = ipaddress.ip_address(item)
                    if addr in ipaddress.ip_network(subnet):
                        candidates.append(str(addr))
                except ValueError:
                    pass
    except Exception as exc:
        log.warning("ARP discovery failed: %s", exc)

    if not candidates:
        candidates = [str(x) for x in ipaddress.ip_network(subnet).hosts()]

    # Keep LAN candidates. Alpha Mini may not expose a TCP port before SDK handshake.
    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as pool:
        for item in pool.map(lambda ip: str(ip), candidates):
            if item:
                found.append(item)
    return found


def _rank_lan_candidates(ips):
    """Keep LAN candidates inside active subnet before SDK probing."""
    local_network = _local_network()
    if not local_network:
        return list(ips)
    subnet = ipaddress.ip_network(local_network)
    ranked = []
    for ip in ips:
        try:
            if ipaddress.ip_address(ip) in subnet:
                ranked.append(ip)
        except ValueError:
            continue
    return ranked[:64]


def _verify_lan_device(ip):
    """Create an SDK device only after the Alpha Mini TCP endpoint responds."""
    try:
        if not _check_host(ip, ALPHA_SDK_TCP_PORT, LAN_CHECK_TIMEOUT):
            return None
        return sdk.WiFiDevice("Alpha Mini", ip, ALPHA_SDK_TCP_PORT, "", "")
    except Exception as exc:
        log.debug("LAN TCP verify failed %s: %s", ip, exc)
        return None


def _read_windows_arp_table(subnet):
    """Return IPv4 -> MAC entries learned by Windows ARP."""
    arp_map = {}
    try:
        arp = subprocess.check_output(["arp", "-a"], text=True, errors="ignore", timeout=5)
        for line in arp.splitlines():
            parts = line.split()
            if len(parts) < 2:
                continue
            try:
                addr = ipaddress.ip_address(parts[0])
            except ValueError:
                continue
            if addr.version != 4 or addr not in subnet:
                continue
            mac = parts[1].replace("-", ":").lower()
            if mac.count(":") == 5:
                arp_map[str(addr)] = mac
    except Exception as exc:
        log.debug("LAN inventory ARP read failed: %s", exc)
    return arp_map


def _bounded_scan_hosts(subnet, local_ip="", arp_ips=()):
    """Return a bounded host list without cutting off the wrong side of a large LAN.

    ARP-known devices are always kept first, then the /24 containing the active
    Windows adapter, then the rest of the subnet until the configured limit.
    With the default 1024-host budget this fully covers /24, /23 and /22 LANs.
    """
    subnet = ipaddress.ip_network(subnet, strict=False)
    ordered = []
    seen = set()

    def add(value):
        try:
            addr = ipaddress.ip_address(str(value))
        except ValueError:
            return
        if addr.version != 4 or addr not in subnet or addr == subnet.network_address or addr == subnet.broadcast_address:
            return
        text = str(addr)
        if text not in seen:
            seen.add(text)
            ordered.append(text)

    for value in arp_ips:
        add(value)

    try:
        adapter_ip = ipaddress.ip_address(str(local_ip)) if local_ip else None
    except ValueError:
        adapter_ip = None
    if adapter_ip and adapter_ip in subnet:
        local_block = ipaddress.ip_network(f"{adapter_ip}/24", strict=False)
        for host in local_block.hosts():
            if host in subnet:
                add(host)
                if len(ordered) >= LAN_CHECK_MAX_HOSTS:
                    return ordered

    if len(ordered) < LAN_CHECK_MAX_HOSTS:
        for host in subnet.hosts():
            add(host)
            if len(ordered) >= LAN_CHECK_MAX_HOSTS:
                break
    return ordered


def _probe_tcp_ports(ip, ports=LAN_DISCOVERY_TCP_PORTS):
    """Return TCP ports accepting connections on a LAN host."""
    open_ports = []
    for port in ports:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(LAN_DISCOVERY_TCP_TIMEOUT)
        try:
            if sock.connect_ex((ip, port)) == 0:
                open_ports.append(port)
        except (OSError, ValueError):
            pass
        finally:
            sock.close()
    return open_ports


def _resolve_hostname(ip):
    """Best-effort reverse DNS; never makes discovery fail."""
    try:
        return socket.gethostbyaddr(ip)[0]
    except (OSError, socket.herror, socket.gaierror):
        return ""


def _sdk_lan_discovery():
    """Public Mini SDK discovery API, as in mini_demo/test/test_connect.py."""
    try:
        _set_sdk_robot_type()
        devices = run(sdk.get_device_list(5), timeout=12)
        return [{"name": str(device.name or "Alpha Mini"),
                 "ip": str(device.address), "address": str(device.address),
                 "port": int(device.port or 0), "type": str(device.type or ""),
                 "server": str(device.server or ""), "alpha_mini": True,
                 "discovery_method": ["sdk-mdns"], "stale": False}
                for device in devices if getattr(device, "address", None)]
    except Exception as exc:
        log.warning("Mini SDK get_device_list failed: %s", exc)
        return []


def _lan_device_scan():
    """Passively discover Alpha Mini candidates without opening an SDK session."""
    started = time.perf_counter()
    wifi = _windows_wifi_context()
    configured_subnet = _local_network()
    if not configured_subnet:
        raise RuntimeError("Không xác định được mạng LAN vật lý")
    subnet = ipaddress.ip_network(configured_subnet, strict=False)

    # Alpha Mini mDNS is authoritative and does not create a control session.
    sdk_devices = _sdk_lan_discovery()
    # SDK targets one configured robot type. Also query the physical Windows
    # adapter for other Alpha Mini firmware variants and multicast fallback.
    adapter_devices = [row for row in _mdns_alpha_scan(timeout=MDNS_SCAN_TIMEOUT) if not row.get("stale")]
    by_ip = {str(row.get("ip") or row.get("address")): row for row in adapter_devices}
    for row in sdk_devices:
        ip = str(row.get("ip") or row.get("address"))
        try:
            if ipaddress.ip_address(ip) not in subnet:
                continue
        except ValueError:
            continue
        by_ip.setdefault(ip, row)
    mdns_devices = list(by_ip.values())
    if mdns_devices:
        health = _lan_health_from_mdns(mdns_devices)
        devices = []
        for item in health.get("results", []) or []:
            ip = str(item.get("ip") or item.get("address") or "")
            if not ip:
                continue
            devices.append({
                "name": str(item.get("name") or "Alpha Mini"),
                "ip": ip,
                "address": ip,
                "port": ALPHA_SDK_TCP_PORT,
                "mdns_port": item.get("mdns_port"),
                "mac": str(item.get("mac") or ""),
                "hostname": str(item.get("server") or ""),
                "reachable": bool(item.get("lan_reachable", True)),
                "sdk_ready": bool(item.get("tcp_reachable")),
                "verified": bool(item.get("verified")),
                "stale": bool(item.get("stale", False)),
                "discovery_method": list(item.get("discovery_method") or ["mdns"]),
                "open_ports": list(item.get("open_ports") or []),
                "alpha_mini": True,
                "model": "Alpha Mini",
            })
        return {
            "ok": True,
            "subnet": str(subnet),
            "interface": health.get("interface", {}),
            "hosts_scanned": len(devices),
            "subnet_hosts_available": max(0, int(subnet.num_addresses) - 2),
            "truncated": False,
            "devices_found": len(devices),
            "devices": devices,
            "discovery": {"mdns": True, "tcp": [ALPHA_SDK_TCP_PORT], "sdk_session_opened": False},
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
            "note": "Phát hiện Alpha Mini thụ động bằng mDNS/TCP; không mở phiên SDK.",
        }

    # Fallback when mDNS is unavailable: probe TCP 8800 only. This may identify
    # candidates, but it deliberately never calls sdk.connect().
    arp_map = _read_windows_arp_table(subnet)
    local_ip = wifi.get("ipv4", "") if wifi else ""
    hosts = _bounded_scan_hosts(subnet, local_ip, arp_map.keys())
    total_hosts = max(0, int(subnet.num_addresses) - 2)
    truncated = total_hosts > len(hosts)
    hits = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=LAN_CHECK_WORKERS) as pool:
        futures = {pool.submit(_check_host, ip, ALPHA_SDK_TCP_PORT, LAN_DISCOVERY_TCP_TIMEOUT): ip for ip in hosts}
        for future in concurrent.futures.as_completed(futures):
            ip = futures[future]
            try:
                if future.result():
                    hits.append(ip)
            except Exception:
                pass
    results = []
    for ip in sorted(set(hits), key=lambda x: tuple(int(part) for part in x.split("."))):
        methods = ["tcp-passive"]
        if ip in arp_map:
            methods.insert(0, "arp")
        results.append({
            "name": "Alpha Mini",
            "ip": ip,
            "address": ip,
            "port": ALPHA_SDK_TCP_PORT,
            "mac": arp_map.get(ip, ""),
            "hostname": _resolve_hostname(ip),
            "reachable": True,
            "sdk_ready": True,
            "verified": False,
            "discovery_method": methods,
            "open_ports": [ALPHA_SDK_TCP_PORT],
            "alpha_mini": True,
            "model": "Alpha Mini",
        })
    return {
        "ok": True,
        "subnet": str(subnet),
        "interface": {
            "name": wifi.get("name", "") if wifi else "",
            "description": wifi.get("description", "") if wifi else "",
            "ipv4": local_ip,
            "network": wifi.get("network", "") if wifi else str(subnet),
        },
        "hosts_scanned": len(hosts),
        "subnet_hosts_available": total_hosts,
        "truncated": truncated,
        "devices_found": len(results),
        "devices": results,
        "discovery": {"mdns": False, "tcp": [ALPHA_SDK_TCP_PORT], "sdk_session_opened": False},
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
        "note": "Fallback TCP 8800 thụ động; chỉ tạo ứng viên, không mở phiên SDK.",
    }

def _lan_health_check_legacy():
    """Passive TCP/8800 fallback used only when Alpha Mini mDNS is unavailable."""
    started = time.perf_counter()
    wifi = _windows_wifi_context()
    configured_subnet = _local_network()
    if not configured_subnet:
        raise RuntimeError("Không xác định được mạng LAN vật lý")
    subnet = ipaddress.ip_network(configured_subnet, strict=False)
    arp_map = _read_windows_arp_table(subnet)
    local_ip = wifi.get("ipv4", "") if wifi else ""
    probe_hosts = _bounded_scan_hosts(subnet, local_ip, arp_map.keys())
    total_hosts = max(0, int(subnet.num_addresses) - 2)
    truncated = total_hosts > len(probe_hosts)

    tcp_hits = []
    tcp_started = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=LAN_CHECK_WORKERS) as pool:
        futures = {pool.submit(_check_host, ip, ALPHA_SDK_TCP_PORT, LAN_CHECK_TIMEOUT): ip for ip in probe_hosts}
        for future in concurrent.futures.as_completed(futures):
            ip = futures[future]
            try:
                if future.result():
                    tcp_hits.append(ip)
            except Exception:
                pass
    tcp_ms = round((time.perf_counter() - tcp_started) * 1000, 2)
    tcp_hits = sorted(set(tcp_hits), key=lambda x: tuple(int(part) for part in x.split(".")))

    with lock:
        already_connected = bool(state.get("connected"))
        current_ip = str((state.get("device") or {}).get("address", ""))
    results = []
    sdk_verified = []
    for ip in tcp_hits:
        active_session = already_connected and ip == current_ip
        if active_session:
            sdk_verified.append(ip)
        results.append({
            "name": "Alpha Mini",
            "ip": ip,
            "address": ip,
            "port": ALPHA_SDK_TCP_PORT,
            "alpha_mini": True,
            "lan_reachable": True,
            "tcp_reachable": True,
            "sdk_reachable": active_session,
            "verified": active_session,
            "latency_ms": None,
            "open_ports": [ALPHA_SDK_TCP_PORT],
            "discovery_method": ["tcp-passive"],
            "reason": "Phiên SDK đang hoạt động" if active_session else "Phát hiện TCP 8800 thụ động; chờ người dùng nhấn Kết nối",
        })
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    return {
        "ok": True,
        "subnet": str(subnet),
        "interface": {
            "preferred": bool(wifi),
            "name": wifi.get("name", "") if wifi else "",
            "description": wifi.get("description", "") if wifi else "",
            "ipv4": local_ip,
            "prefix_length": wifi.get("prefix") if wifi else None,
            "network": wifi.get("network", "") if wifi else str(subnet),
            "excluded_virtual_vpn": True,
        },
        "hosts_scanned": len(probe_hosts),
        "subnet_hosts_available": total_hosts,
        "truncated": truncated,
        "arp_hosts": len(arp_map),
        "tcp_port": ALPHA_SDK_TCP_PORT,
        "tcp_candidates": len(tcp_hits),
        "sdk_verified": len(sdk_verified),
        "sdk_verified_ips": sdk_verified,
        "results": results,
        "tcp_scan_ms": tcp_ms,
        "elapsed_ms": elapsed_ms,
        "verification_limit": 0,
        "discovery_mode": "passive_tcp_8800_fallback",
        "note": "Chỉ phát hiện TCP 8800; không gọi sdk.connect trong quá trình quét.",
    }

def _lan_health_from_mdns(mdns_devices):
    """Build LAN health from authoritative Alpha Mini mDNS advertisements."""
    started = time.perf_counter()
    wifi = _windows_wifi_context()
    configured_subnet = _local_network()
    if not configured_subnet:
        raise RuntimeError("Không xác định được mạng LAN vật lý")
    subnet = ipaddress.ip_network(configured_subnet, strict=False)
    arp_map = _read_windows_arp_table(subnet)

    with lock:
        already_connected = bool(state.get("connected"))
        current = dict(state.get("device") or {})
    current_ip = str(current.get("address", ""))
    current_port = int(current.get("port", 0) or 0)

    results = []
    sdk_verified = []
    tcp_candidates = 0
    advertised_ports = []

    for raw in mdns_devices:
        ip = str(raw.get("ip") or raw.get("address") or "").strip()
        try:
            if not ip or ipaddress.ip_address(ip) not in subnet:
                continue
        except ValueError:
            continue
        advertised_port = int(raw.get("port", 0) or 0)
        if advertised_port > 0:
            advertised_ports.append(advertised_port)
        # mDNS tells us which IP belongs to an Alpha Mini. The Python SDK's
        # actual control WebSocket is fixed at the configured SDK port (8800 by
        # default), not the high SRV port advertised by mDNS.
        sdk_port = ALPHA_SDK_TCP_PORT
        tcp_ok = _check_host(ip, sdk_port, timeout=max(0.4, LAN_CHECK_TIMEOUT))
        if tcp_ok:
            tcp_candidates += 1

        item = {
            "name": str(raw.get("name") or "Alpha Mini"),
            "ip": ip,
            "address": ip,
            "port": sdk_port,
            "mdns_port": advertised_port if advertised_port > 0 else None,
            "mac": arp_map.get(ip, ""),
            "server": str(raw.get("server") or ""),
            "service_type": str(raw.get("type") or ""),
            "alpha_mini": True,
            "mdns_discovered": True,
            "stale": bool(raw.get("stale", False)),
            "age_seconds": raw.get("age_seconds"),
            "lan_reachable": (not bool(raw.get("stale", False))) or ip in arp_map,
            "tcp_reachable": tcp_ok,
            "sdk_reachable": False,
            "verified": False,
            "open_ports": [sdk_port] if tcp_ok else [],
            "discovery_method": list(dict.fromkeys(["mdns", *raw.get("discovery_method", []), *(["tcp"] if tcp_ok else [])])),
            "latency_ms": None,
            "reason": "Alpha Mini mDNS detected; SDK TCP 8800 is not reachable" if not tcp_ok else "Alpha Mini mDNS + SDK TCP 8800 detected",
        }

        if already_connected and ip == current_ip and (current_port in (0, sdk_port)):
            item.update(
                sdk_reachable=True,
                verified=True,
                reason="Alpha Mini đang kết nối",
                discovery_method=["mdns", "tcp", "sdk"],
            )
            sdk_verified.append(ip)
            results.append(item)
            continue

        # The bundled SDK has one global WebSocket client. Discovery/health must
        # never call sdk.connect()/release(), otherwise a polling health request
        # can close the user's persistent control session while Connect is still
        # handshaking. mDNS proves robot identity; TCP 8800 is only a transport
        # preflight. The explicit /api/connect endpoint owns the SDK session.
        if tcp_ok:
            if already_connected:
                item["reason"] = "Alpha Mini mDNS + TCP 8800 OK; SDK handshake skipped while another robot is connected"
            else:
                item["reason"] = "Alpha Mini mDNS + TCP 8800 OK; sẵn sàng kết nối SDK"
        results.append(item)

    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    unique_ports = sorted(set(advertised_ports))
    return {
        "ok": True,
        "subnet": str(subnet),
        "interface": {
            "preferred": bool(wifi),
            "name": wifi.get("name", "") if wifi else "",
            "description": wifi.get("description", "") if wifi else "",
            "ipv4": wifi.get("ipv4", "") if wifi else "",
            "prefix_length": wifi.get("prefix") if wifi else None,
            "network": wifi.get("network", "") if wifi else str(subnet),
            "excluded_virtual_vpn": True,
        },
        "hosts_scanned": len(results),
        "subnet_hosts_available": max(0, int(subnet.num_addresses) - 2),
        "truncated": False,
        "arp_hosts": len(arp_map),
        "tcp_port": ALPHA_SDK_TCP_PORT,
        "advertised_ports": unique_ports,
        "tcp_candidates": tcp_candidates,
        "sdk_verified": len(sdk_verified),
        "sdk_verified_ips": sdk_verified,
        "devices_found": len(results),
        "results": results,
        "tcp_scan_ms": None,
        "elapsed_ms": elapsed_ms,
        "verification_limit": len(results),
        "discovery_mode": "mdns_identity_sdk_8800",
        "note": "Alpha Mini được phát hiện bằng mDNS trên adapter LAN vật lý; port SRV chỉ là metadata discovery, còn Python SDK điều khiển qua WebSocket TCP 8800.",
    }


def _lan_health_check():
    """Single-flight LAN discovery with short caching for UI concurrency."""
    with lan_health_lock:
        now = time.monotonic()
        cached = lan_health_cache.get("value")
        if cached is not None and lan_health_cache.get("expires_at", 0.0) > now:
            return json.loads(json.dumps(cached, ensure_ascii=False))

        mdns_devices = _mdns_alpha_scan()
        if mdns_devices:
            result = _lan_health_from_mdns(mdns_devices)
        else:
            result = _lan_health_check_legacy()
            result["discovery_mode"] = "legacy_tcp_8800_fallback"

        lan_health_cache["value"] = result
        lan_health_cache["expires_at"] = time.monotonic() + LAN_HEALTH_CACHE_TTL
        return json.loads(json.dumps(result, ensure_ascii=False))


def _lan_candidates_as_devices():
    """Create verified SDK devices from LAN candidates."""
    devices = []
    candidates = _rank_lan_candidates(_fallback_ip_scan())
    log.info("LAN candidate scan found %s IP(s)", len(candidates))

    for ip in candidates:
        device = _verify_lan_device(ip)
        if device:
            devices.append(device)

    log.info("LAN verified device(s): %s", len(devices))
    return devices


def _filter_verified_devices(devices):
    """Remove fake LAN entries created from raw IP scanning."""
    target = ALPHA_TARGET_EDU.lower().strip()
    if not target:
        return devices

    matched = []
    for device in devices:
        values = " ".join([
            str(getattr(device, "name", "")),
            str(getattr(device, "address", "")),
            str(getattr(device, "ip", "")),
        ]).lower()
        if target in values:
            matched.append(device)

    if matched:
        log.info("Verified EDU target %s: %s device(s)", ALPHA_TARGET_EDU, len(matched))
        return matched

    log.info("No exact EDU match yet, returning LAN candidates for connect probe")
    return devices


def _discover_uncached():
    """Discover Alpha Mini passively; never create an SDK control session."""
    # An explicitly configured IP is only a discovery hint. Actual sdk.connect()
    # is reserved for the /api/connect path triggered by an operator action.
    robot_ip = ALPHA_ROBOT_IP.strip()
    if robot_ip and _check_host(robot_ip, ALPHA_SDK_TCP_PORT, LAN_CHECK_TIMEOUT):
        return [{
            "name": ALPHA_TARGET_EDU or "Alpha Mini",
            "address": robot_ip,
            "ip": robot_ip,
            "port": ALPHA_SDK_TCP_PORT,
            "type": "",
            "server": "",
            "alpha_mini": True,
            "reachable": True,
            "sdk_ready": True,
            "verified": False,
            "stale": False,
            "open_ports": [ALPHA_SDK_TCP_PORT],
            "discovery": ["manual_ip", "tcp-passive"],
        }]

    scan = _lan_device_scan()
    result = []
    for item in scan.get("devices", []) or []:
        ip = str(item.get("ip") or item.get("address") or "").strip()
        if not ip:
            continue
        result.append({
            "name": str(item.get("name") or "Alpha Mini"),
            "address": ip,
            "ip": ip,
            "port": int(item.get("port") or ALPHA_SDK_TCP_PORT),
            "type": str(item.get("type") or item.get("service_type") or ""),
            "server": str(item.get("server") or item.get("hostname") or ""),
            "alpha_mini": True,
            "reachable": bool(item.get("reachable", True)),
            "sdk_ready": bool(item.get("sdk_ready", False)),
            "verified": bool(item.get("verified", False)),
            "stale": bool(item.get("stale", False)),
            "age_seconds": item.get("age_seconds"),
            "open_ports": list(item.get("open_ports") or []),
            "discovery": list(item.get("discovery_method") or ["lan-passive"]),
        })
    if ALPHA_TARGET_EDU:
        matched=[row for row in result if ALPHA_TARGET_EDU.lower() in str(row.get("name") or "").lower()]
        if matched:
            result=matched
    log.info("Passive LAN discovery found %s robot candidate(s); SDK session not opened", len(result))
    return result

def discover():
    """Serialize discovery calls and briefly cache the verified LAN result."""
    with discovery_lock:
        now = time.monotonic()
        cached = discovery_cache.get("value")
        if cached is not None and discovery_cache.get("expires_at", 0.0) > now:
            return [dict(item) for item in cached]

        result = _discover_uncached()
        discovery_cache["value"] = [dict(item) for item in result]
        discovery_cache["expires_at"] = time.monotonic() + DISCOVERY_RESULT_CACHE_TTL
        return result


def connect(device):
    """Connect once and preserve an already-live singleton SDK session."""
    with connect_lock:
        last_error = None
        address = str(getattr(device, "address", "")).strip()
        requested_port = int(getattr(device, "port", -1) or -1)
        if not address:
            raise ValueError("Robot address/IP is required")
        try:
            parsed = ipaddress.ip_address(address)
            if parsed.version != 4:
                raise ValueError
        except ValueError as exc:
            raise ValueError("Robot address phải là IPv4 hợp lệ") from exc

        port = ALPHA_SDK_TCP_PORT
        if requested_port not in (-1, 0, port):
            log.info("Ignoring mDNS/requested port %s for %s; SDK control uses %s", requested_port, address, port)

        session = _sdk_session_snapshot()
        with lock:
            current = dict(state.get("device") or {})
        current_ip = str(current.get("address") or "")
        # Idempotent connect is critical: a second Connect request must not close
        # the WebSocket that is already successfully controlling this same robot.
        if session.get("alive") and session.get("ip") == address and current_ip in ("", address):
            with lock:
                state["connected"] = True
                state["device"] = {"name": getattr(device, "name", "Alpha Mini") or "Alpha Mini", "address": address, "port": port}
                state["last_error"] = None
                state["last_seen"] = time.time()
                state["auto_connect_paused"] = False
            return True

        if not _check_host(address, port, timeout=max(0.5, LAN_CHECK_TIMEOUT)):
            with lock:
                state["connected"] = False
                state["last_error"] = f"TCP {address}:{port} không phản hồi"
            return False

        # If another singleton session is alive, switch cleanly once. Do not rely
        # on sdk.connect() to close it implicitly while another request is scanning.
        if session.get("alive"):
            _safe_sdk_release(timeout=3)

        _set_sdk_robot_type()
        requested_name = getattr(device, "name", "Alpha Mini") or "Alpha Mini"
        device = sdk.WiFiDevice(
            requested_name,
            address,
            port,
            getattr(device, "type", ""),
            getattr(device, "server", ""),
        )
        # SDK WiFiDevice truncates a character if s_type is empty (manual IP).
        if not device.type:
            device.name = requested_name
        for attempt in range(1, SDK_CONNECT_RETRIES + 1):
            try:
                log.info("SDK connect attempt %s/%s device=%s address=%s:%s", attempt, SDK_CONNECT_RETRIES, device.name, address, port)
                ok = bool(run(sdk.connect(device), timeout=SDK_CONNECT_TIMEOUT))
                session = _sdk_session_snapshot()
                if ok and session.get("alive") and session.get("ip") == address:
                    with lock:
                        state["connected"] = True
                        state["device"] = {"name": device.name, "address": address, "port": port}
                        state["last_error"] = None
                        state["last_seen"] = time.time()
                        state["auto_connect_paused"] = False
                    _invalidate_runtime_caches()
                    log.info("Alpha Mini connected %s:%s", address, port)
                    return True
                last_error = "SDK connect returned without a live WebSocket"
            except Exception as exc:
                last_error = str(exc) or exc.__class__.__name__
                log.warning("SDK connect failed attempt=%s error=%s", attempt, last_error)
            _safe_sdk_release(timeout=2)
            if attempt < SDK_CONNECT_RETRIES:
                time.sleep(0.8)

        with lock:
            state["connected"] = False
            state["last_error"] = last_error or "SDK connect failed"
        _invalidate_runtime_caches()
        return False


def _auto_connect_candidates():
    with lock:
        previous = dict(state.get("device") or {})
    candidates = []
    if previous.get("address"):
        candidates.append(previous)
    if ALPHA_ROBOT_IP:
        candidates.append({"name": ALPHA_TARGET_EDU or "Alpha Mini", "address": ALPHA_ROBOT_IP, "port": ALPHA_SDK_TCP_PORT})
    # In bridge-managed multi-robot mode AUTO_CONNECT is disabled. A worker is
    # sticky to the exact address explicitly assigned through /api/connect and
    # may only reconnect that address. Never roam to another discovered robot.
    if AUTO_CONNECT:
        try:
            for item in discover():
                if item.get("stale"):
                    continue
                candidates.append(item)
        except Exception as exc:
            log.debug("Auto-connect discovery failed: %s", exc)

    unique = []
    seen = set()
    for item in candidates:
        address = str(item.get("address") or item.get("ip") or "").strip()
        if not address or address in seen:
            continue
        seen.add(address)
        unique.append({
            "name": str(item.get("name") or "Alpha Mini"),
            "address": address,
            "port": ALPHA_SDK_TCP_PORT,
            "type": str(item.get("type") or item.get("service_type") or ""),
            "server": str(item.get("server") or ""),
        })
    unique.sort(key=lambda item: (item["name"], tuple(int(p) for p in item["address"].split("."))))
    return unique


def auto_connect_once():
    with lock:
        if state.get("auto_connect_paused"):
            return False
    session = _sdk_session_snapshot()
    if session.get("alive"):
        with lock:
            state["connected"] = True
            state["last_seen"] = time.time()
        return True
    for item in _auto_connect_candidates():
        device = sdk.WiFiDevice(item["name"], item["address"], ALPHA_SDK_TCP_PORT, item["type"], item["server"])
        if connect(device):
            with lock:
                state["last_auto_connect"] = time.time()
                state["reconnect_count"] = int(state.get("reconnect_count", 0)) + 1
            return True
    return False


def _connection_supervisor():
    time.sleep(0.8)
    while True:
        try:
            session = _sdk_session_snapshot()
            with lock:
                current = dict(state.get("device") or {})
                paused = bool(state.get("auto_connect_paused"))
                marked_connected = bool(state.get("connected"))
            expected_ip = str(current.get("address") or "")
            healthy = bool(session.get("alive")) and (not expected_ip or session.get("ip") == expected_ip)
            if healthy:
                with lock:
                    state["connected"] = True
                    state["last_seen"] = time.time()
                    state["last_error"] = None
            else:
                if marked_connected:
                    with lock:
                        state["connected"] = False
                        state["last_error"] = "SDK WebSocket disconnected; reconnecting"
                    _invalidate_runtime_caches()
                if not paused and ((expected_ip and AUTO_RECONNECT) or AUTO_CONNECT) and not connect_lock.locked():
                    auto_connect_once()
        except Exception as exc:
            log.debug("Connection supervisor warning: %s", exc)
        time.sleep(AUTO_CONNECT_INTERVAL)


class Handler(BaseHTTPRequestHandler):
    def send_json(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError) as exc:
            log.info("HTTP client disconnected before response %s %s: %s", code, self.path, exc)

    def do_GET(self):
        path = urlparse(self.path).path
        log.info("GET %s", path)
        if path == "/health":
            return self.send_json(200, {
                "ok": True,
                "status": "ok",
                "service": "alpha-mini-worker",
                "port": PORT,
                "windows_only": True,
                "persistent_sdk_loop": True,
                "robot": {
                    "name": ALPHA_TARGET_EDU or "Alpha Mini",
                    "ip": ALPHA_ROBOT_IP,
                    "port": ALPHA_SDK_TCP_PORT,
                    "source": "code-default" if ALPHA_ROBOT_IP == DEFAULT_ALPHA_ROBOT_IP and ALPHA_TARGET_EDU == DEFAULT_ALPHA_TARGET_EDU else "environment-override",
                },
            })
        if path == "/api/camera/status":
            return self.send_json(200, _camera_status())
        if path == "/api/camera/frame":
            with lock:
                connected = bool(state.get("connected"))
            if not connected:
                return self.send_json(409, {"ok": False, "state": "offline", "error": "Robot is not connected"})
            sequence, jpeg = _camera_wait_for_frame(after_sequence=-1, timeout=0.2)
            if not jpeg:
                return self.send_json(503, {
                    "ok": False,
                    "state": "waiting-first-frame",
                    "error": "Camera producer has not produced a frame yet",
                })
            with camera_callback_lock:
                meta = dict(camera_frame_state)
            try:
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(jpeg)))
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
                self.send_header("Pragma", "no-cache")
                self.send_header("X-Frame-Sequence", str(sequence))
                self.send_header("X-Robot-Path", str(meta.get("pic_path") or ""))
                self.send_header("X-Frame-Bytes", str(len(jpeg)))
                self.send_header("X-Capture-Ms", str(meta.get("capture_ms") or ""))
                self.send_header("X-Frame-Width", str(meta.get("width") or ""))
                self.send_header("X-Frame-Height", str(meta.get("height") or ""))
                self.send_header("X-Frame-Source", str(meta.get("source") or "snapshot-fallback"))
                self.end_headers()
                self.wfile.write(jpeg)
                return
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                return
        if path == "/api/camera/mjpeg":
            with lock:
                connected = bool(state.get("connected"))
            if not connected:
                return self.send_json(409, {"ok": False, "state": "offline", "error": "Robot is not connected"})
            stream = _camera_stream_public_state()
            if not stream.get("running") or not stream.get("has_frame"):
                return self.send_json(503, {
                    "ok": False,
                    "state": "silent-preview-unavailable",
                    "stream_ready": False,
                    "take_picture_disabled": True,
                    "source_mode": "sauron-template-preview",
                    "error": "Silent camera preview has no frame",
                })
            try:
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
                self.send_header("Pragma", "no-cache")
                self.send_header("X-AlphaMini-Source-Mode", "silent-camera-preview")
                self.end_headers()
                sequence = -1
                while True:
                    with lock:
                        if not state.get("connected"):
                            break
                    if not _camera_stream_public_state().get("running"):
                        break
                    sequence, jpeg = _camera_wait_for_frame(after_sequence=sequence, timeout=5.0)
                    if not jpeg:
                        continue
                    header = (
                        b"--frame\r\n"
                        b"Content-Type: image/jpeg\r\n"
                        + f"Content-Length: {len(jpeg)}\r\n".encode("ascii")
                        + f"X-Frame-Sequence: {sequence}\r\n\r\n".encode("ascii")
                    )
                    self.wfile.write(header)
                    self.wfile.write(jpeg)
                    self.wfile.write(b"\r\n")
                    self.wfile.flush()
                return
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                return
            except Exception as exc:
                log.warning("Camera MJPEG client ended: %s", exc)
                return
        if path == "/api/metrics":
            realtime_queue_depth = command_queue.qsize()
            serial_action_queue_depth = action_queue.qsize()
            action_queue_snapshot = _action_queue_snapshot()
            with lock:
                return self.send_json(200, {
                    "command_queue_depth": realtime_queue_depth,
                    "action_queue_depth": serial_action_queue_depth,
                    "command_count": state["command_count"],
                    "dropped_move_count": state["dropped_move_count"],
                    "dropped_command_count": state["dropped_command_count"],
                    "interrupt_count": state["interrupt_count"],
                    "current_command": state["current_command"],
                    "last_command": state["last_command"],
                    "last_command_latency_ms": state["last_command_latency_ms"],
                    "action_queue": action_queue_snapshot,
                    "serial_actions_enabled": SERIAL_ACTIONS,
                    "fast_move_enabled": FAST_MOVE,
                    "fast_action_enabled": FAST_ACTION,
                    "fast_tts_enabled": FAST_TTS,
                })
        if path == "/api/bluetooth/status":
            return self.send_json(200, {"bridge": {"available": False}, "available": False})
        if path == "/api/volume":
            try:
                reading = read_robot_volume(force=False, timeout=12)
                return self.send_json(200, reading)
            except Exception as exc:
                log.warning("Real robot volume not available: %s", exc)
                with lock:
                    state["volume_verified"] = False
                    state["volume"] = None
                    state["volume_source"] = None
                    state["volume_raw"] = None
                    state["volume_updated_at"] = None
                return self.send_json(503, {
                    "ok": False, "volume": None, "volume_verified": False,
                    "volume_source": "unavailable",
                    "error": "Không đọc được âm lượng thực tế từ Android: " + str(exc)[:180],
                })
        if path == "/api/battery":
            try:
                result = read_battery(timeout=BATTERY_PROBE_TIMEOUT)
                return self.send_json(200, {"ok": True, "battery": result.get("level"), "status": result.get("status"), "source": result.get("source", "robot-sysfs-8801")})
            except Exception as exc:
                with lock:
                    cached = state.get("battery")
                return self.send_json(504, {"ok": False, "battery": cached, "error": str(exc), "source": "robot-sysfs-8801"})
        if path == "/api/status":
            with lock:
                response = dict(state)
                response["runtime"] = "alphamini-native"
                response["configuration"] = {
                    "robot_name": ALPHA_TARGET_EDU or "Alpha Mini",
                    "robot_ip": ALPHA_ROBOT_IP,
                    "robot_port": ALPHA_SDK_TCP_PORT,
                    "configuration_source": "code-default" if ALPHA_ROBOT_IP == DEFAULT_ALPHA_ROBOT_IP and ALPHA_TARGET_EDU == DEFAULT_ALPHA_TARGET_EDU else "environment-override",
                }
                return self.send_json(200, response)
        if path == "/api/actions":
            try:
                return self.send_json(200, {"actions": get_action_catalog()})
            except Exception as e:
                return self.send_json(409, {"actions": [], "error": str(e)})
        if path == "/api/audio-list":
            try:
                return self.send_json(200, {"audio": get_audio_catalog()})
            except Exception as e:
                return self.send_json(409, {"audio": [], "error": str(e)})
        if path == "/api/language":
            try:
                result = get_robot_language()
                return self.send_json(200 if result.get("ok") else 502, result)
            except Exception as e:
                return self.send_json(409, {"ok": False, "error": str(e), "supported_languages": ["en_US", "ru_RU"]})
        if path == "/api/discover":
            try:
                return self.send_json(200, {"devices": discover()})
            except Exception as e:
                log.exception("Discovery failed")
                return self.send_json(500, {"error": str(e)})
        if path == "/api/lan/scan":
            try:
                return self.send_json(200, _lan_device_scan())
            except Exception as e:
                log.exception("LAN device scan failed")
                return self.send_json(500, {"ok": False, "error": str(e)})
        if path == "/api/lan/health-check":
            try:
                return self.send_json(200, _lan_health_check())
            except Exception as e:
                log.exception("LAN health-check failed")
                return self.send_json(500, {"ok": False, "error": str(e)})
        return self.send_json(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/connect":
            length = int(self.headers.get("Content-Length", 0))
            if length > 32_768:
                return self.send_json(413, {"error": "Request quá lớn"})
            data = json.loads(self.rfile.read(length) or b"{}")
            address = str(data.get("address", "")).strip()
            if not address:
                return self.send_json(400, {"error": "address không được để trống"})
            try:
                ipaddress.ip_address(address)
            except ValueError:
                return self.send_json(400, {"error": "address phải là IPv4 hợp lệ"})
            raw_port = data.get("port", ALPHA_SDK_TCP_PORT)
            port = int(raw_port) if raw_port not in (None, "", 0, -1) else ALPHA_SDK_TCP_PORT
            device = sdk.WiFiDevice(
                data.get("name", "Alpha Mini"),
                address,
                port,
                data.get("type", ""),
                data.get("server", ""),
            )
            try:
                with lock:
                    state["auto_connect_paused"] = False
                    state["device"] = {
                        "name": str(data.get("name") or "Alpha Mini"),
                        "address": address,
                        "port": ALPHA_SDK_TCP_PORT,
                        "type": str(data.get("type") or ""),
                        "server": str(data.get("server") or ""),
                    }
                ok = connect(device)
                if ok:
                    _start_sound_tracking(address)
                with lock:
                    error = state.get("last_error")
                return self.send_json(200 if ok else 502, {
                    "connected": ok,
                    "error": None if ok else error or "SDK connect failed",
                    "address": address,
                    "port": ALPHA_SDK_TCP_PORT,
                })
            except Exception as e:
                return self.send_json(500, {"connected": False, "error": str(e)})
        if path == "/api/camera/snapshot":
            length = int(self.headers.get("Content-Length", 0))
            if length:
                self.rfile.read(length)
            # Deliberately disabled: TakePicture/CMD 9 makes Alpha Mini perform
            # a physical photo action and play the shutter sound.
            return self.send_json(410, {
                "ok": False,
                "state": "take-picture-disabled",
                "take_picture_disabled": True,
                "request_command": None,
                "error": "TakePicture/CMD 9 is disabled. Use the silent Sauron preview stream.",
            })
        if path == "/api/camera/start":
            length = int(self.headers.get("Content-Length", 0))
            if length:
                self.rfile.read(length)
            with lock:
                connected = bool(state.get("connected"))
            if not connected:
                return self.send_json(409, {
                    "ok": False,
                    "state": "offline",
                    "stream_ready": False,
                    "stream_available": False,
                    "error": "Robot is not connected",
                })
            # Live camera uses Sauron's TEMPLATE_PREVIEW subscriber over Android
            # Messenger. It never invokes TakePicture/CMD 9 and therefore does
            # not trigger the robot's photo action or shutter audio.
            _camera_start_stream()
            sequence, jpeg = _camera_wait_for_frame(after_sequence=-1, timeout=35.0)
            stream = _camera_stream_public_state()
            if not jpeg:
                return self.send_json(200, {
                    "ok": False,
                    "state": "waiting-silent-preview",
                    "stream_ready": False,
                    "stream_available": False,
                    "transport": "mjpeg",
                    "stream_type": "mjpeg",
                    "continuous_camera": bool(stream.get("running")),
                    "source_mode": "sauron-template-preview",
                    "true_live_ready": False,
                    "request_command": None,
                    "take_picture_disabled": True,
                    "frame_stream": stream,
                    "error": stream.get("last_error") or "Silent Sauron preview has no frame yet",
                    "message": "Đang chờ frame preview im lặng từ camera Alpha Mini.",
                })
            with camera_callback_lock:
                meta = dict(camera_frame_state)
            return self.send_json(200, {
                "ok": True,
                "state": "live-frame",
                "stream_ready": True,
                "stream_available": True,
                "transport": "mjpeg",
                "stream_type": "mjpeg",
                "stream_url": "/api/camera/mjpeg",
                "continuous_camera": True,
                "source_mode": "sauron-template-preview",
                "true_live_ready": True,
                "request_command": None,
                "take_picture_disabled": True,
                "protocol": "Sauron CameraService Messenger TEMPLATE_PREVIEW=1",
                "sequence": sequence,
                "width": meta.get("width"),
                "height": meta.get("height"),
                "frame_source": meta.get("source"),
                "message": "Đã nhận frame preview im lặng trực tiếp từ Sauron CameraService.",
            })
        if path == "/api/camera/stop":
            length = int(self.headers.get("Content-Length", 0))
            if length:
                self.rfile.read(length)
            _camera_stop_stream()
            return self.send_json(200, {
                "ok": True,
                "state": "stopped",
                "stream_ready": False,
                "stream_available": False,
                "transport": "mjpeg",
                "stream_type": "mjpeg",
                "source_mode": "sauron-template-preview",
                "take_picture_disabled": True,
            })
        if path == "/api/language":
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            language = str(data.get("language", "")).strip()
            if language not in {"en_US", "ru_RU"}:
                return self.send_json(400, {"ok": False, "error": "Ngôn ngữ không được hỗ trợ", "supported_languages": ["en_US", "ru_RU"]})
            try:
                result = set_robot_language(language)
                return self.send_json(200 if result.get("ok") else 502, result)
            except Exception as e:
                return self.send_json(500, {"ok": False, "language": language, "error": str(e), "supported_languages": ["en_US", "ru_RU"]})
        if path == "/api/speech/recognise-multilingual":
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            try:
                limit = int(data.get("time_limit_ms", 5000))
            except (TypeError, ValueError):
                return self.send_json(400, {"ok": False, "error": "invalid time_limit_ms"})
            prompt = str(data.get("initial_prompt") or "")[:800]
            lesson_mode = str(data.get("lesson_mode") or "general").strip().lower()
            hotwords = str(data.get("hotwords") or "").strip()
            wake_only = data.get("wake_only", False)
            if type(wake_only) is not bool:
                return self.send_json(400, {"ok": False, "error": "wake_only must be boolean"})
            language = str(data.get("language") or ("en" if wake_only else "auto")).strip().lower()
            if language not in ({"en"} if wake_only else {"auto", "vi", "en"}) or lesson_mode not in {"general", "alphabet", "vocabulary"} or len(hotwords) > 240:
                return self.send_json(400, {"ok": False, "error": "invalid ASR profile"})
            try:
                result = recognise_robot_speech_multilingual(
                    limit, initial_prompt=prompt, language=language,
                    lesson_mode=lesson_mode, hotwords=hotwords,
                    wake_only=wake_only
                )
                if not result.get("available") and not result.get("captured"):
                    return self.send_json(503, result)
                return self.send_json(200, result)
            except Exception as exc:
                return self.send_json(500, {"ok": False, "captured": False, "error": str(exc)})

        if path == "/api/speech/recognise":
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            try:
                time_limit_ms = int(data.get("time_limit_ms", 5000))
            except (TypeError, ValueError):
                return self.send_json(400, {"ok": False, "error": "time_limit_ms phải là số"})
            asr_text = str(data.get("asr_text", "") or "").strip()[:120]
            stop_tts_before = bool(data.get("stop_tts_before", True))
            try:
                result = recognise_robot_speech(
                    time_limit_ms, asr_text=asr_text, stop_tts_before=stop_tts_before
                )
                return self.send_json(200 if result.get("ok") else 502, result)
            except Exception as e:
                return self.send_json(500, {"ok": False, "text": "", "error": str(e)})
        if path == "/api/audio/record-probe":
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            try:
                limit = int(data.get("time_limit_ms", 2500))
            except (TypeError, ValueError):
                return self.send_json(400, {"ok": False, "error": "invalid time_limit_ms"})
            try:
                result = record_robot_audio_probe(limit)
                return self.send_json(200 if result.get("ok") else 502, result)
            except Exception as exc:
                return self.send_json(500, {"ok": False, "error": str(exc)})

        if path == "/api/speech/stop":
            try:
                result = stop_robot_speech_recognition()
                return self.send_json(200 if result.get("ok") else 502, result)
            except Exception as e:
                return self.send_json(500, {"ok": False, "error": str(e)})
        if path == "/api/move":
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            with lock:
                if not state["connected"]:
                    return self.send_json(409, {"error": "Robot chưa kết nối"})
            direction = str(data.get("direction", "")).upper()
            if direction not in {"FORWARD", "BACKWARD", "LEFTWARD", "RIGHTWARD"}:
                return self.send_json(400, {"error": "Invalid direction"})
            try:
                payload = {
                    "direction": direction,
                    "step": int(data.get("step", 1)),
                    "sync_id": data.get("sync_id"),
                    "execute_at_ms": data.get("execute_at_ms"),
                }
                return self.send_json(202, enqueue_command("move", payload, priority=10))
            except queue.Full:
                return self.send_json(429, {"error": "Command queue full"})
        if path == "/api/tts":
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            text = str(data.get("text", "")).strip()
            if not text or len(text) > 1000:
                return self.send_json(400, {"error": "text must be 1-1000 characters"})
            with lock:
                if not state["connected"]:
                    return self.send_json(409, {"error": "Robot chưa kết nối"})
            try:
                payload = {
                    "text": text,
                    "reliable": bool(data.get("reliable", False)),
                    "sync_id": data.get("sync_id"),
                    "execute_at_ms": data.get("execute_at_ms"),
                }
                return self.send_json(202, enqueue_command("tts", payload, priority=50))
            except queue.Full:
                return self.send_json(429, {"error": "Command queue full"})
        if path == "/api/audio/play-local":
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            audio_name = str(data.get("audio_name") or "wakeup_1").strip()
            try:
                result = play_local_notification(audio_name, data.get("volume", 0.75))
                return self.send_json(200 if result.get("ok") else 502, result)
            except Exception as e:
                return self.send_json(500, {"ok": False, "audio_name": audio_name, "error": str(e)})
        if path == "/api/audio/play-url":
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            try:
                result = play_listening_audio(str(data.get("url") or ""), float(data.get("volume", 0.75)))
                return self.send_json(200 if result.get("ok") else 502, result)
            except (ValueError, TypeError) as exc:
                return self.send_json(400, {"ok": False, "error": str(exc)})
            except Exception as exc:
                return self.send_json(409, {"ok": False, "error": str(exc)})
        if path == "/api/audio/stop":
            try:
                result = stop_listening_audio()
                return self.send_json(200 if result.get("ok") else 502, result)
            except Exception as exc:
                return self.send_json(409, {"ok": False, "error": str(exc)})
        if path == "/api/stop-tts":
            try:
                result = interrupt_now(tts=True)
                return self.send_json(200 if result.get("ok") else 502, result)
            except Exception as e:
                return self.send_json(500, {"ok": False, "error": str(e)})
        if path == "/api/volume":
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            try:
                percent = max(0, min(int(data.get("volume", 50)), 100))
            except (TypeError, ValueError):
                return self.send_json(400, {"ok": False, "error": "volume must be 0-100"})
            with lock:
                if not state["connected"]:
                    return self.send_json(409, {"ok": False, "error": "Robot is not connected"})
            try:
                ok = bool(run(sdk.change_volume(float(percent) / 100.0), timeout=8))
                if not ok:
                    return self.send_json(502, {"ok": False, "volume": None, "requested_volume": percent,
                                                "volume_verified": False, "error": "SDK không xác nhận đặt âm lượng"})
                with lock:
                    state["volume"] = None
                    state["volume_verified"] = False
                    state["volume_updated_at"] = None
                try:
                    time.sleep(0.25)
                    actual = read_robot_volume(force=True, timeout=12)
                    actual["requested_volume"] = percent
                    return self.send_json(200, actual)
                except Exception as read_exc:
                    log.warning("Volume set acknowledged, but Android readback failed: %s", read_exc)
                    return self.send_json(200, {
                        "ok": True, "volume": None, "volume_verified": False,
                        "volume_source": "readback_unavailable", "requested_volume": percent,
                        "warning": "Đã gửi lệnh đặt âm lượng nhưng chưa xác minh được giá trị thực: " + str(read_exc)[:160],
                    })
            except Exception as e:
                return self.send_json(500, {"ok": False, "volume": percent, "error": str(e)})
        if path == "/api/action":
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            action_name = str(data.get("action_name", data.get("action", ""))).strip()
            if not action_name or len(action_name) > 160:
                return self.send_json(400, {"error": "action_name must be 1-160 characters"})
            with lock:
                if not state["connected"]:
                    return self.send_json(409, {"error": "Robot chưa kết nối"})
            try:
                payload = {
                    "action_name": action_name,
                    "sync_id": data.get("sync_id"),
                    "execute_at_ms": data.get("execute_at_ms"),
                }
                return self.send_json(202, enqueue_command("action", payload, priority=20))
            except queue.Full:
                return self.send_json(429, {"error": "Command queue full"})
        if path == "/api/stop-action":
            try:
                result = interrupt_now(action=True)
                return self.send_json(200 if result.get("ok") else 502, result)
            except Exception as e:
                return self.send_json(500, {"ok": False, "error": str(e)})
        if path == "/api/stop-all":
            try:
                result = interrupt_now(all_commands=True)
                return self.send_json(200 if result.get("ok") else 502, result)
            except Exception as e:
                return self.send_json(500, {"ok": False, "error": str(e)})
        if path == "/api/release":
            try:
                _safe_sdk_release(timeout=5)
            except Exception as e:
                log.warning("SDK release warning: %s", e)
            with lock:
                state["connected"] = False
                state["device"] = None
                state["last_seen"] = time.time()
                state["last_error"] = None
                state["auto_connect_paused"] = True
            _invalidate_runtime_caches()
            return self.send_json(200, {"released": True, "auto_connect_paused": True})
        return self.send_json(404, {"error": "not found"})


def main():
    _start_battery_callback_server()
    log.info("Alpha Mini Windows Worker listening %s:%s", HOST, PORT)
    threading.Thread(target=_connection_supervisor, daemon=True, name=f"alpha-connection-supervisor-{PORT}").start()
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
