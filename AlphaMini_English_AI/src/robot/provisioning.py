"""Native BLE provisioning adapter. Credentials exist only in the request."""
from __future__ import annotations

import re
import threading
import time

from . import service as s
from .ble_runtime import ensure_ble_bridge

_lock = threading.RLock()
_devices = {}
_networks = {}
_TTL = 600


def remember_scan(rows):
    """Restrict provisioning to Alpha Mini candidates from the latest scan."""
    with _lock:
        _devices.clear()
        _networks.clear()
        for row in rows:
            address = str(row.get("address") or "").upper()
            if row.get("alpha_mini_candidate") is True and re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", address):
                _devices[address] = (time.monotonic(), str(row.get("name") or ""))


def _target(address):
    address = address.strip().upper()
    with _lock:
        item = _devices.get(address)
        if not item or time.monotonic() - item[0] > _TTL:
            raise ValueError("Hãy quét BLE và chọn lại robot Alpha Mini.")
        return address, item[1]


def _request(path, payload, timeout):
    ensure_ble_bridge()
    try:
        return s.worker_ble_request(path, "POST", payload, timeout=timeout)
    except Exception as exc:
        raise RuntimeError("Không nhận được phản hồi BLE. Kiểm tra robot đang ở gần, Bluetooth và chế độ thiết lập mạng.") from exc


def scan_wifi(address):
    address, name = _target(address)
    with _lock:
        _networks.pop(address, None)
    result = _request("/api/device/wifi-scan", {"address": address, "name": name}, 90)
    if not result.get("ok"):
        return {"ok": False, "stage": result.get("stage"), "error": str(result.get("error") or "Robot không trả về mạng Wi-Fi.")[:250]}
    networks = []
    for row in result.get("networks") or []:
        if row.get("ssid") and row.get("bssid") and row.get("capabilities") is not None:
            networks.append({key: row.get(key) for key in ("ssid", "bssid", "capabilities", "level", "current")})
    with _lock:
        _networks[address] = (time.monotonic(), networks)
    return {"ok": bool(networks), "networks": networks,
            "error": None if networks else "Robot chưa phát hiện mạng Wi-Fi có thể cấu hình."}


def configure_wifi(address, ssid, bssid, password):
    address, name = _target(address)
    with _lock:
        cached = _networks.get(address)
        network = next((row for row in cached[1] if row["ssid"] == ssid and row["bssid"] == bssid), None) if cached and time.monotonic() - cached[0] <= _TTL else None
    if not network:
        raise ValueError("Hãy quét lại Wi-Fi từ robot và chọn mạng.")
    if len(password) > 128:
        raise ValueError("Mật khẩu Wi-Fi quá dài.")
    result = _request("/api/device/wifi-config", {
        "address": address, "name": name, "ssid": ssid, "bssid": bssid,
        "capabilities": network["capabilities"], "password": password, "verify": "1",
    }, 240)
    # Do not relay protocol frames, raw notifications or submitted credentials.
    lan = result.get("lan_verification") or {}
    robot = lan.get("robot") or {}
    error_code = result.get("error_code")
    messages = {1: "Mật khẩu Wi-Fi không đúng.", 4: "Robot kết nối Wi-Fi quá thời gian.",
                11: "Mạng yêu cầu xác thực không được hỗ trợ.", 13: "Robot không vào được Wi-Fi.",
                14: "Thiết bị khác đang giữ phiên thiết lập BLE."}
    return {"ok": result.get("ok") is True, "stage": result.get("stage"),
            "wifi_link_connected": result.get("wifi_link_connected"),
            "verified_by_ble": result.get("verified_by_ble") is True,
            "verified_by_lan": result.get("verified_by_lan") is True,
            "ip": robot.get("ip") if lan.get("verified") is True else None,
            "error_code": error_code,
            "error": None if result.get("ok") else messages.get(error_code, "Robot chưa xác nhận thiết lập Wi-Fi. Kiểm tra chế độ mạng và thử quét LAN.")}
