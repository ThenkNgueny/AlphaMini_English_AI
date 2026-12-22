"""Read-only, bounded health checks for AlphaMini Studio.

No robot command, BLE scan, discovery, camera start or microphone recording is
executed. Every probe targets the local loopback services; data returned to the
browser deliberately omits PINs, credentials, raw transcripts and private logs.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def probe_local_json(base_url: str, path: str, *, timeout: float = 1.0) -> dict:
    """Probe *only* internal HTTP endpoints; prevent configuration-driven SSRF."""
    value = str(base_url or "").rstrip("/")
    try:
        parts = urlsplit(value)
        valid_port = parts.port is not None and 1 <= parts.port <= 65535
    except ValueError:
        valid_port = False
        parts = urlsplit("http://localhost")
    if (parts.scheme != "http" or parts.hostname not in {"127.0.0.1", "::1", "localhost"}
            or parts.username or parts.password or not valid_port):
        return {"reachable": False, "latency_ms": None, "error": "Local service URL invalid"}
    started = time.perf_counter()
    try:
        with urlopen(Request(value + path, headers={"Accept": "application/json"}),
                     timeout=max(0.2, min(float(timeout), 2.0))) as response:
            if response.status != 200:
                raise RuntimeError("HTTP " + str(response.status))
            import json
            payload = json.loads(response.read(32_768))
            if not isinstance(payload, dict):
                raise ValueError("service returned invalid response")
            return {
                "reachable": True,
                "latency_ms": round((time.perf_counter() - started) * 1000),
                "ok": payload.get("ok") is not False,
                "service": str(payload.get("service") or "")[:64],
                "model": str(payload.get("model") or "")[-90:].replace("\\", "/").rsplit("/", 1)[-1],
                "compute_type": str(payload.get("compute_type") or "")[:20],
                "connected": bool(payload.get("connected")),
            }
    except Exception:
        # Never expose exception URLs, stack traces or host network details.
        return {"reachable": False, "latency_ms": None, "error": "Không phản hồi"}


def _component(key: str, label: str, state: str, detail: str,
               *, latency_ms=None, action: str = "", meta: dict | None = None) -> dict:
    return {
        "id": key, "label": label, "state": state, "detail": detail,
        "latency_ms": latency_ms, "action": action, "meta": meta or {},
    }


def collect_health(*, robot_rows: list[dict], slot_rows: list[dict],
                   asr_enabled: bool, asr_url: str, ble_url: str, worker_url: str,
                   camera_helper_available: bool, listening_track_count: int,
                   auth_required: bool = True, probe=probe_local_json) -> dict:
    """Compose one consistent system snapshot; at most 3 parallel local probes."""
    with ThreadPoolExecutor(max_workers=3, thread_name_prefix="alpha-diagnostics") as pool:
        futures = {
            "asr": pool.submit(probe, asr_url, "/health") if asr_enabled else None,
            "ble": pool.submit(probe, ble_url, "/api/health"),
            "worker": pool.submit(probe, worker_url, "/api/status"),
        }
        checks = {key: (f.result() if f is not None else {"reachable": False})
                  for key, f in futures.items()}
    connected = [row for row in robot_rows if row.get("connected") is True]
    relevant = [row for row in robot_rows if row.get("connected") is True or row.get("online") is True]
    worker = checks["worker"]
    ble = checks["ble"]
    asr = checks["asr"]
    components = [
        _component("bridge", "Web Bridge", "ready",
                   ("API đang phản hồi; điều khiển yêu cầu đăng nhập bằng PIN."
                    if auth_required else "API đang phản hồi ở chế độ cục bộ; không yêu cầu đăng nhập."),
                   meta={"auth_required": bool(auth_required)}),
        _component("worker", "Robot SDK Worker", "ready" if worker.get("reachable") else "degraded",
                   "Worker phản hồi trên máy Windows." if worker.get("reachable")
                   else "Không nhận được trạng thái từ SDK Worker.",
                   latency_ms=worker.get("latency_ms"),
                   action="" if worker.get("reachable") else "Chạy CHECK-MINI.bat và kiểm tra logs/lan-8770.err.log.",
                   meta={"configured_slots": len(slot_rows)}),
        _component("ble", "Bluetooth Bridge", "ready" if ble.get("reachable") else "degraded",
                   "Dịch vụ Bluetooth phản hồi." if ble.get("reachable")
                   else "Dịch vụ Bluetooth chưa phản hồi hoặc không có adapter tương thích.",
                   latency_ms=ble.get("latency_ms"),
                   action="" if ble.get("reachable") else "Kiểm tra Bluetooth Windows và logs/ble-8766.err.log."),
        _component("asr", "Whisper Offline ASR",
                   ("ready" if asr.get("reachable") and asr.get("ok") else "degraded")
                   if asr_enabled else "standby",
                   (f"Whisper {asr.get('model') or 'CPU'} · {asr.get('compute_type') or 'CPU'}."
                    if asr_enabled and asr.get("reachable") and asr.get("ok")
                    else "Whisper được bật nhưng chưa phản hồi; dùng dự phòng SDK nếu khả dụng."
                    if asr_enabled else "Whisper chưa bật; khả năng nhận diện tùy thuộc SDK robot."),
                   latency_ms=asr.get("latency_ms"),
                   action="" if asr.get("reachable") else "Kiểm tra models/, asr_vendor/ và logs/asr-8798.err.log.",
                   meta={"enabled": bool(asr_enabled)}),
        _component("robots", "Robot kết nối", "ready" if connected else "standby",
                   f"{len(connected)} robot đang kết nối SDK; {len(relevant)} thiết bị khả dụng.",
                   meta={"connected": len(connected), "available": len(relevant)}),
        _component("camera", "Camera (tùy chọn)",
                   "standby",
                   "Module preview đã đóng gói. Chỉ xác nhận LIVE khi có JPEG thật từ robot."
                   if camera_helper_available else "Thiếu module silent_preview.dex trong bản phần mềm.",
                   action="" if camera_helper_available else "Cập nhật bản phát hành có tools/camera/silent_preview.dex.",
                   meta={"helper_installed": camera_helper_available, "live_verified": False}),
        _component("listening", "Bài nghe mẫu MP3", "ready" if listening_track_count else "degraded",
                   f"Có {listening_track_count} file MP3 mẫu trên máy."
                   if listening_track_count else "Chưa cài file MP3 mẫu; mục này không kiểm tra thư viện transcript TXT.",
                   meta={"sample_tracks": int(listening_track_count)}),
    ]
    critical = [item for item in components if item["state"] == "degraded"
                and item["id"] in {"worker", "ble", "asr"}]
    overall = ("degraded" if critical else "ready" if connected else "standby")
    return {
        "ok": True,
        "overall": overall,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "generated_ms": round(time.time() * 1000),
        "components": components,
        "summary": {
            "ready": sum(item["state"] == "ready" for item in components),
            "standby": sum(item["state"] == "standby" for item in components),
            "degraded": sum(item["state"] == "degraded" for item in components),
            "connected_robots": len(connected),
            "detected_robots": len(relevant),
            "configured_worker_slots": len(slot_rows),
        },
        "robots": [
            {
                "id": str(row.get("robot_id") or "")[:100],
                "name": str(row.get("name") or "Alpha Mini")[:100],
                "connected": bool(row.get("connected")),
                "health": str(row.get("health_state") or "UNKNOWN")[:25],
                "error": str(row.get("last_health_error") or "")[:140] if not row.get("connected") else "",
            }
            for row in relevant[:32]
        ],
        "notice": "Đây là kiểm tra dịch vụ và trạng thái đã ghi nhận. Không tự kết nối robot hoặc bật camera.",
    }
