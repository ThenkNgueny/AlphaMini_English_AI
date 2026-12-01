from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import re
import socket
import struct
import subprocess
import threading
import time
import uuid as uuidlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse
from urllib.request import urlopen

try:
    from mini.pb2.blebindorswitchwifi_pb2 import (
        BindOrSwitchWifiRequest,
        BindOrSwitchWifiResponse,
    )
except ImportError:
    BindOrSwitchWifiRequest = None
    BindOrSwitchWifiResponse = None

try:
    from bleak import BleakClient, BleakScanner
except ImportError:
    BleakScanner = None
    BleakClient = None

try:
    from winrt.windows.devices.bluetooth import BluetoothConnectionStatus, BluetoothDevice
    from winrt.windows.devices.enumeration import DeviceInformation
except ImportError:
    BluetoothConnectionStatus = None
    BluetoothDevice = None
    DeviceInformation = None

# Standard UUIDs are retained for Alpha Mini compatibility and as discovery hints only.
BATTERY_SERVICE = "0000180f-0000-1000-8000-00805f9b34fb"
BATTERY_LEVEL = "00002a19-0000-1000-8000-00805f9b34fb"

# Confirmed Alpha Mini Wi-Fi provisioning transport from the decoded MainApp.
ALPHA_MINI_WIFI_SERVICE_UUID = "10057e66-28bd-4c3e-a030-08b4982739bc"
ALPHA_MINI_WIFI_PROVISION_UUID = "d2f9ff26-ad08-4bd3-8436-9b8f33bdea76"
ALPHA_MINI_WIFI_PROVISION_NOTIFY_UUID = "7e0dffa2-c44f-48ac-a39e-3fce46d9aabb"
ALPHA_MINI_HANDSHAKE_REQUEST_CMD_ID = 0
ALPHA_MINI_HANDSHAKE_RESPONSE_CMD_ID = 1000
ALPHA_MINI_WIFI_REQUEST_CMD_ID = 32
ALPHA_MINI_WIFI_RESPONSE_CMD_ID = 1032
# PacketUtil/BleClient use MiniMessage.versionCode=1 for BLE handshake and Wi-Fi traffic.
ALPHA_MINI_WIFI_CHANNEL_VERSION = 1
ALPHA_MINI_WIFI_REQUEST_VERSION = 168
ALPHA_MINI_WIFI_MSG_TYPE_REQUEST = 2
ALPHA_MINI_WIFI_PACKET_HEADER = b"\xfb\xbf"
ALPHA_MINI_WIFI_PACKET_TRAILER = b"\x01\xed"
ALPHA_MINI_WIFI_FRAGMENT_DATA_SIZE = 16

HOST = os.getenv("ALPHA_MINI_BLE_HOST", "0.0.0.0")
PORT = int(os.getenv("ALPHA_MINI_BLE_PORT", "8766"))
SCAN_TIMEOUT = float(os.getenv("ALPHA_MINI_BLE_TIMEOUT", "6"))
TARGET_SCAN_TIMEOUT = max(1.0, min(SCAN_TIMEOUT, float(os.getenv("ALPHA_MINI_BLE_TARGET_TIMEOUT", "3.5"))))

logging.basicConfig(
    level=os.getenv("ALPHA_MINI_LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("alpha-mini-ble-windows")

last_scan: list[dict] = []
last_scan_metadata: dict[str, object] = {"scan_time": None, "raw_count": 0, "unnamed_count": 0}
connected_devices: dict[str, BleakClient] = {}
selected_devices: dict[str, str] = {}
device_state: dict[str, dict] = {}
# Windows exposes one physical BLE radio. Serializing GATT/scan operations avoids
# overlapping WinRT sessions that make Alpha Mini provisioning intermittently
# fail with GATT services Unreachable while private BLE addresses rotate.
ble_radio_lock = threading.RLock()


def _run_ble_serial(coro):
    """Run one BLE coroutine at a time on the single Windows Bluetooth radio."""
    with ble_radio_lock:
        runner = getattr(asyncio, "run")
        return runner(coro)


def normalize_address(value: object) -> str:
    return "".join(c for c in str(value or "").lower() if c.isalnum())


def normalize_uuid(value: object) -> str:
    return str(value or "").strip().lower()


def classify_device(name: str) -> dict[str, bool | str]:
    raw = str(name or "").strip()
    text = raw.lower()
    # UBTECH Alpha Mini commonly advertises an EDU_* identifier instead of the
    # marketing model name. Treat the exact EDU naming convention as a strong
    # Alpha Mini signal and expose a canonical model for the UI.
    alpha = text.startswith("edu_") or "alpha mini" in text or "alphamini" in text
    vention = "vention" in text or re.search(r"\be07\b", text) is not None
    model = "Alpha Mini" if alpha else ("Vention E07" if vention else "")
    return {"alpha_mini_candidate": alpha, "vention_e07_candidate": vention, "model": model}


def manufacturer_data_to_json(value: object) -> dict[str, str]:
    try:
        return {
            str(key): item.hex() if isinstance(item, bytes) else str(item)
            for key, item in dict(value or {}).items()
        }
    except Exception:
        return {}


def remember_device(info: dict) -> dict:
    address = str(info.get("address") or "")
    key = normalize_address(address)
    if not key:
        return info
    state = device_state.setdefault(key, {})
    state.update(info)
    state["last_seen"] = time.time()
    return state


async def scan_ble():
    """Return the complete raw Windows BLE advertisement set without candidate filtering."""
    if BleakScanner is None:
        raise RuntimeError("bleak chưa được cài")

    scan_started = time.time()
    found = await BleakScanner.discover(timeout=SCAN_TIMEOUT, return_adv=True)
    devices = []
    unnamed_count = 0
    for address, item in found.items():
        device, adv = item
        raw_name = device.name or adv.local_name or ""
        if not raw_name:
            unnamed_count += 1
        classification = classify_device(raw_name)
        devices.append(
            remember_device(
                {
                    "name": raw_name or "(unnamed BLE device)",
                    "model": classification.get("model") or raw_name or "Unknown BLE device",
                    "address": address,
                    "rssi": getattr(adv, "rssi", None),
                    "service_uuids": list(adv.service_uuids or []),
                    "manufacturer_data": manufacturer_data_to_json(adv.manufacturer_data),
                    **classification,
                    "metadata": {
                        "local_name": getattr(adv, "local_name", None),
                        "service_data": manufacturer_data_to_json(getattr(adv, "service_data", {})),
                        "tx_power": getattr(adv, "tx_power", None),
                        "platform_data": str(getattr(adv, "platform_data", "")),
                    },
                }
            )
        )

    global last_scan, last_scan_metadata
    last_scan = sorted(devices, key=lambda x: (x.get("rssi") is not None, x.get("rssi", -999)), reverse=True)
    last_scan_metadata = {
        "scan_time": time.time(),
        "raw_count": len(last_scan),
        "unnamed_count": unnamed_count,
        "duration_seconds": round(time.time() - scan_started, 3),
    }
    selected_devices.clear()
    for item in last_scan:
        selected_devices[item["address"]] = item.get("name", "")
    return last_scan


async def _resolve_ble_device(address: str, name_hint: str | None = None):
    """Resolve a fresh BLEDevice object, tolerating Alpha Mini private-address rotation."""
    if BleakScanner is None:
        raise RuntimeError("bleak chưa được cài")

    requested_address = str(address or "").strip()
    requested_key = normalize_address(requested_address)
    if not name_hint:
        name_hint = selected_devices.get(requested_address)
    if not name_hint and requested_key:
        name_hint = str((device_state.get(requested_key) or {}).get("name") or "").strip()
    name_hint = str(name_hint or "").strip()

    # Fast path: stop scanning immediately when the known robot advertises.
    # Full discover below remains the reliability fallback when WinRT misses it.
    finder = getattr(BleakScanner, "find_device_by_filter", None)
    if callable(finder) and (requested_key or name_hint):
        observed_name = {"value": ""}

        def target_filter(device, adv):
            raw_name = str(getattr(device, "name", None) or getattr(adv, "local_name", None) or "").strip()
            actual_address = str(getattr(device, "address", None) or "").strip()
            if requested_key and normalize_address(actual_address) == requested_key:
                observed_name["value"] = raw_name
                return True
            if name_hint and raw_name == name_hint:
                observed_name["value"] = raw_name
                return True
            return False

        try:
            device = await finder(target_filter, timeout=TARGET_SCAN_TIMEOUT)
            if device is not None:
                actual_address = str(getattr(device, "address", None) or requested_address).strip()
                raw_name = observed_name["value"] or str(getattr(device, "name", None) or name_hint).strip()
                return device, actual_address, raw_name
        except Exception as exc:
            log.debug("Targeted BLE resolve failed; falling back to full scan: %s", exc)

    found = await BleakScanner.discover(timeout=SCAN_TIMEOUT, return_adv=True)
    alpha_candidates = []
    for found_address, item in found.items():
        device, adv = item
        raw_name = str(device.name or adv.local_name or "").strip()
        actual_address = str(getattr(device, "address", None) or found_address or "").strip()
        if requested_key and normalize_address(actual_address) == requested_key:
            return device, actual_address, raw_name
        if name_hint and raw_name == name_hint:
            return device, actual_address, raw_name
        if classify_device(raw_name).get("alpha_mini_candidate"):
            alpha_candidates.append((device, actual_address, raw_name))

    known_name = str(name_hint or "")
    if (known_name.lower().startswith("edu_") or "alpha mini" in known_name.lower() or "alphamini" in known_name.lower()) and len(alpha_candidates) == 1:
        return alpha_candidates[0]

    raise RuntimeError(
        f"BLE device not found after fresh scan (address={requested_address!r}, name={name_hint!r})"
    )


async def connect_ble_device(address: str):
    if BleakClient is None:
        raise RuntimeError("bleak chưa được cài")
    requested_address = str(address or "").strip()
    existing = connected_devices.get(requested_address)
    if existing is not None and existing.is_connected:
        state = device_state.setdefault(normalize_address(requested_address), {})
        state["gatt_connected"] = True
        state["last_seen"] = time.time()
        return {"connected": True, "address": requested_address, "resolved_address": requested_address, "reused": True}

    name_hint = selected_devices.get(requested_address) or str(
        (device_state.get(normalize_address(requested_address)) or {}).get("name") or ""
    )
    device, resolved_address, resolved_name = await _resolve_ble_device(requested_address, name_hint)
    client = BleakClient(device)
    await client.connect()
    connected_devices[resolved_address] = client
    if requested_address != resolved_address:
        selected_devices[requested_address] = resolved_name
    selected_devices[resolved_address] = resolved_name
    state = device_state.setdefault(normalize_address(resolved_address), {"address": resolved_address})
    state.update({
        "address": resolved_address,
        "name": resolved_name or state.get("name"),
        "gatt_connected": bool(client.is_connected),
        "last_seen": time.time(),
        "requested_address": requested_address,
    })
    return {
        "connected": bool(client.is_connected),
        "address": requested_address,
        "resolved_address": resolved_address,
        "name": resolved_name,
        "reused": False,
    }


async def connect_ble_devices(addresses):
    results = []
    for address in addresses:
        try:
            results.append(await connect_ble_device(address))
        except Exception as exc:
            results.append({"connected": False, "address": address, "error": str(exc)})
    return {"devices": results, "connected_count": sum(1 for x in results if x.get("connected"))}


async def _get_client(address: str, temporary: bool = True):
    client = connected_devices.get(address)
    if client is None or not client.is_connected:
        client = BleakClient(address)
        await client.connect()
        if not temporary:
            connected_devices[address] = client
    return client


async def inspect_ble_device(address: str):
    """Return complete GATT inventory, including descriptors, before battery parsing."""
    if BleakClient is None:
        raise RuntimeError("bleak chưa được cài")

    client = connected_devices.get(address)
    temporary = client is None or not client.is_connected
    if temporary:
        client = await _get_client(address, temporary=True)

    try:
        services = []
        for service in client.services:
            chars = []
            for char in service.characteristics:
                descriptors = []
                for descriptor in char.descriptors:
                    descriptors.append({"uuid": str(descriptor.uuid), "handle": getattr(descriptor, "handle", None)})
                chars.append(
                    {
                        "uuid": str(char.uuid),
                        "properties": list(char.properties),
                        "descriptors": descriptors,
                        "handle": getattr(char, "handle", None),
                    }
                )
            services.append({"uuid": str(service.uuid), "description": str(getattr(service, "description", "")), "characteristics": chars})

        state = device_state.setdefault(normalize_address(address), {"address": address})
        state.update({"services": services, "gatt_dumped_at": time.time(), "last_seen": time.time()})
        return {"ok": True, "address": address, "services": services, "descriptor_count": sum(len(c["descriptors"]) for s in services for c in s["characteristics"])}
    finally:
        if temporary and client.is_connected:
            await client.disconnect()


async def windows_bluetooth_devices():
    if BluetoothDevice is None or DeviceInformation is None:
        return []
    try:
        selector = BluetoothDevice.get_device_selector()
        infos = await DeviceInformation.find_all_async(selector)
        result = []
        for info in infos:
            try:
                device = await BluetoothDevice.from_id_async(info.id)
                if device is None:
                    continue
                pairing = getattr(info, "pairing", None)
                result.append(
                    {
                        "name": device.name or info.name or "(unnamed Bluetooth device)",
                        "address": f"{int(device.bluetooth_address):012X}",
                        "system_connected": device.connection_status == BluetoothConnectionStatus.CONNECTED,
                        "paired": bool(getattr(pairing, "is_paired", False)),
                        "source": "windows",
                    }
                )
            except Exception:
                continue
        return result
    except Exception:
        return []


def _parse_battery_bytes(raw: bytes | bytearray | None):
    if not raw:
        return None
    value = int(raw[0])
    return value if 0 <= value <= 100 else None


def _vendor_battery_mapping() -> dict[str, str]:
    """Optional explicit mapping learned/configured after GATT dump.

    Format: E07_BATTERY_UUIDS='left=uuid,right=uuid,case=uuid'
    No vendor UUID is assumed by default.
    """
    mapping = {}
    raw = os.getenv("E07_BATTERY_UUIDS", "")
    for part in raw.split(","):
        if "=" in part:
            role, uuid = part.split("=", 1)
            role, uuid = role.strip().lower(), normalize_uuid(uuid)
            if role in {"left", "right", "case", "overall"} and uuid:
                mapping[uuid] = role
    return mapping


async def read_battery(address: str):
    """Read battery data only after GATT discovery.

    Standard 0x180F/0x2A19 is exposed as overall. Left/right/case are populated
    only when an explicitly identified vendor characteristic is configured; this
    prevents inventing battery values from arbitrary vendor characteristics.
    """
    if BleakClient is None:
        raise RuntimeError("bleak chưa được cài")

    client = connected_devices.get(address)
    temporary = client is None or not client.is_connected
    if temporary:
        client = await _get_client(address, temporary=True)

    result = {
        "address": address,
        "left": None,
        "right": None,
        "case": None,
        "overall": None,
        "source": {},
        "gatt_dumped": False,
        "time": time.time(),
        "error": None,
    }
    try:
        # Always perform a full GATT inventory first. This is the authoritative source
        # for identifying services/characteristics; no vendor UUID is guessed.
        gatt = await inspect_ble_device(address)
        result["gatt_dumped"] = True
        vendor_mapping = _vendor_battery_mapping()

        for service in gatt.get("services", []):
            service_uuid = normalize_uuid(service["uuid"])
            for char in service.get("characteristics", []):
                char_uuid = normalize_uuid(char["uuid"])
                role = None
                if service_uuid == BATTERY_SERVICE and char_uuid == BATTERY_LEVEL:
                    role = "overall"
                elif char_uuid in vendor_mapping:
                    role = vendor_mapping[char_uuid]
                if role is None:
                    continue
                raw = await client.read_gatt_char(char_uuid)
                value = _parse_battery_bytes(raw)
                if value is not None:
                    result[role] = value
                    result["source"][role] = char_uuid

        known = [result[x] for x in ("left", "right", "case") if result[x] is not None]
        if result["overall"] is None and known:
            result["overall"] = round(sum(known) / len(known))
            result["source"]["overall"] = "derived-average(left,right,case)"

        result["connected"] = bool(client.is_connected)
        state = device_state.setdefault(normalize_address(address), {"address": address})
        state.update({"battery": result, "gatt_connected": bool(client.is_connected), "last_seen": time.time()})
        return result
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result
    finally:
        if temporary and client.is_connected:
            await client.disconnect()


async def connected_inventory():
    system = await windows_bluetooth_devices()
    # Preserve known GATT-connected devices even if WinRT inventory does not expose
    # them in this moment. This makes the bridge useful for unpaired/discoverable BLE.
    merged = {normalize_address(d.get("address")): d for d in system if d.get("address")}
    for address, client in list(connected_devices.items()):
        if client.is_connected:
            key = normalize_address(address)
            merged.setdefault(key, {"name": device_state.get(key, {}).get("name", "BLE device"), "address": address, "source": "bleak"})

    result = []
    for key, device in merged.items():
        address = device.get("address", "")
        state = device_state.setdefault(key, {})
        entry = {**state, **device, "gatt_connected": False, "gatt_status": "offline", "battery": None, "battery_source": None, "services": [], "characteristics": [], "error": None}
        client = connected_devices.get(address)
        try:
            if client is None or not client.is_connected:
                # Only actively open GATT for Windows-connected devices. Do not scan from WSL.
                if not device.get("system_connected"):
                    result.append(entry)
                    continue
                client = BleakClient(address)
                await client.connect()
                connected_devices[address] = client
            entry["gatt_connected"] = bool(client.is_connected)
            entry["gatt_status"] = "connected" if client.is_connected else "offline"
            gatt = await inspect_ble_device(address)
            entry["services"] = [s["uuid"] for s in gatt.get("services", [])]
            entry["characteristics"] = [
                {"service": s["uuid"], "uuid": c["uuid"], "properties": c["properties"], "descriptors": c["descriptors"]}
                for s in gatt.get("services", []) for c in s.get("characteristics", [])
            ]
            battery = await read_battery(address)
            entry["battery"] = battery.get("overall")
            entry["battery_data"] = battery
            entry["battery_source"] = battery.get("source", {}).get("overall")
        except Exception as exc:
            entry["error"] = f"{type(exc).__name__}: {exc}"
            entry["gatt_status"] = "error"
        state.update(entry)
        result.append(entry)

    return {"ok": True, "count": len(result), "connected": sum(1 for x in result if x.get("gatt_connected")), "devices": result, "source": "Windows WinRT + Bleak GATT", "timestamp": time.time(), "winrt": BluetoothDevice is not None, "bleak": BleakClient is not None}


async def ble_connection_status():
    inventory = await connected_inventory()
    return {"devices": [{"address": x["address"], "connected": x["gatt_connected"]} for x in inventory["devices"]]}


async def ble_read(address: str, uuid: str):
    client = connected_devices.get(address)
    if client is None or not client.is_connected:
        await connect_ble_device(address)
        client = connected_devices[address]
    data = await client.read_gatt_char(uuid)
    return {"ok": True, "address": address, "uuid": uuid, "length": len(data), "payload_hex": bytes(data).hex()}


async def ble_write(address: str, uuid: str, data: bytes):
    client = connected_devices.get(address)
    if client is None or not client.is_connected:
        await connect_ble_device(address)
        client = connected_devices[address]
    await client.write_gatt_char(uuid, data)
    return {"ok": True, "address": address, "uuid": uuid, "length": len(data), "payload_hex": data.hex()}


async def ble_disconnect(address: str):
    client = connected_devices.pop(address, None)
    if client is not None and client.is_connected:
        await client.disconnect()
    state = device_state.setdefault(normalize_address(address), {"address": address})
    state["gatt_connected"] = False
    state["last_seen"] = time.time()
    return {"ok": True, "address": address, "connected": False}


async def ble_read_services(address: str):
    return await inspect_ble_device(address)


async def ble_subscribe(address: str, uuid: str):
    client = connected_devices.get(address)
    if client is None or not client.is_connected:
        await connect_ble_device(address)
        client = connected_devices[address]

    async def handler(sender, data):
        state = device_state.setdefault(normalize_address(address), {})
        state.setdefault("notifications", []).append({"sender": str(sender), "data": bytes(data).hex(), "time": time.time()})

    await client.start_notify(uuid, handler)
    return {"ok": True, "address": address, "uuid": uuid, "subscribed": True}


def _alpha_wifi_encode_varint(value: int) -> bytes:
    if value < 0:
        raise ValueError("negative protobuf varint")
    out = bytearray()
    while value > 0x7F:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _alpha_wifi_proto_field_varint(field_number: int, value: int) -> bytes:
    return _alpha_wifi_encode_varint((field_number << 3) | 0) + _alpha_wifi_encode_varint(value)


def _alpha_wifi_proto_field_bytes(field_number: int, value: bytes) -> bytes:
    return _alpha_wifi_encode_varint((field_number << 3) | 2) + _alpha_wifi_encode_varint(len(value)) + value


def _alpha_wifi_build_bind_request(data: dict, request_version: int) -> bytes:
    config = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if BindOrSwitchWifiRequest is not None:
        request = BindOrSwitchWifiRequest()
        request.data = config
        request.versionCode = request_version
        return request.SerializeToString()
    return _alpha_wifi_proto_field_bytes(1, config.encode("utf-8")) + _alpha_wifi_proto_field_varint(2, request_version)


def _alpha_ble_build_frames(command_id: int, body: bytes, send_serial: int) -> list[bytes]:
    """Mirror PacketUtil -> BleMessage -> MiniBleProto -> devide() from MainApp."""
    header = b"".join([
        _alpha_wifi_proto_field_varint(1, command_id),
        _alpha_wifi_proto_field_varint(2, send_serial),
        _alpha_wifi_proto_field_varint(5, ALPHA_MINI_WIFI_MSG_TYPE_REQUEST),
    ])
    code_mao = _alpha_wifi_proto_field_bytes(1, header) + _alpha_wifi_proto_field_bytes(2, body)
    declared_len = len(code_mao) + 6
    packet = (
        ALPHA_MINI_WIFI_PACKET_HEADER
        + bytes([ALPHA_MINI_WIFI_CHANNEL_VERSION])
        + struct.pack(">H", declared_len)
        + code_mao
        + ALPHA_MINI_WIFI_PACKET_TRAILER
    )
    transfer_id = random.randint(0, 0x7FFE)
    frames = []
    for index, offset in enumerate(range(0, len(packet), ALPHA_MINI_WIFI_FRAGMENT_DATA_SIZE), start=1):
        part = packet[offset : offset + ALPHA_MINI_WIFI_FRAGMENT_DATA_SIZE]
        frames.append(part + struct.pack(">H", transfer_id) + struct.pack(">H", index))
    return frames


def _alpha_wifi_build_frames(data: dict, send_serial: int, request_version: int) -> list[bytes]:
    body = _alpha_wifi_build_bind_request(data, request_version)
    return _alpha_ble_build_frames(ALPHA_MINI_WIFI_REQUEST_CMD_ID, body, send_serial)


def _alpha_ble_build_handshake_frames(client_uuid: str, send_serial: int) -> list[bytes]:
    # BluetoothHandShakeRequest fields from decoded MainApp:
    # 1 clientLan, 2 clientVersionName, 3 clientVersionCode, 4 deviceCountry,
    # 5 deviceType (ANDROID_MOBILE=1), 6 uuid, 7 sessionId.
    body = b"".join([
        _alpha_wifi_proto_field_bytes(1, b"en"),
        _alpha_wifi_proto_field_bytes(2, b"alphamini-web"),
        _alpha_wifi_proto_field_varint(3, ALPHA_MINI_WIFI_REQUEST_VERSION),
        _alpha_wifi_proto_field_bytes(4, b"VN"),
        _alpha_wifi_proto_field_varint(5, 1),
        _alpha_wifi_proto_field_bytes(6, client_uuid.encode("utf-8")),
    ])
    return _alpha_ble_build_frames(ALPHA_MINI_HANDSHAKE_REQUEST_CMD_ID, body, send_serial)


def _alpha_wifi_read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    value = 0
    shift = 0
    while pos < len(buf):
        item = buf[pos]
        pos += 1
        value |= (item & 0x7F) << shift
        if not item & 0x80:
            return value, pos
        shift += 7
        if shift > 63:
            break
    raise ValueError("invalid protobuf varint")


def _alpha_wifi_parse_proto_fields(buf: bytes) -> dict[int, list[tuple[int, object]]]:
    fields: dict[int, list[tuple[int, object]]] = {}
    pos = 0
    while pos < len(buf):
        key, pos = _alpha_wifi_read_varint(buf, pos)
        field_number, wire_type = key >> 3, key & 7
        if wire_type == 0:
            value, pos = _alpha_wifi_read_varint(buf, pos)
        elif wire_type == 2:
            size, pos = _alpha_wifi_read_varint(buf, pos)
            value = buf[pos : pos + size]
            pos += size
        else:
            raise ValueError(f"unsupported protobuf wire type {wire_type}")
        fields.setdefault(field_number, []).append((wire_type, value))
    return fields


class _AlphaWifiFragmentAssembler:
    def __init__(self):
        self.transfer_id: int | None = None
        self.expected_serial = 1
        self.buffer = bytearray()

    def reset(self):
        self.transfer_id = None
        self.expected_serial = 1
        self.buffer.clear()

    def feed(self, raw: bytes) -> bytes | None:
        if len(raw) < 4:
            return None
        payload = raw[:-4]
        transfer_id = struct.unpack(">H", raw[-4:-2])[0]
        serial = struct.unpack(">H", raw[-2:])[0]
        if self.transfer_id is None or transfer_id != self.transfer_id or serial == 1:
            self.transfer_id = transfer_id
            self.expected_serial = 1
            self.buffer.clear()
        if serial != self.expected_serial:
            self.reset()
            return None
        self.buffer.extend(payload)
        self.expected_serial += 1
        packet = bytes(self.buffer)
        if len(packet) < 5 or packet[:2] != ALPHA_MINI_WIFI_PACKET_HEADER:
            return None
        declared_len = struct.unpack(">H", packet[3:5])[0]
        total_len = declared_len + 1
        if len(packet) < total_len:
            return None
        complete = packet[:total_len]
        self.reset()
        return complete


def _alpha_wifi_decode_response(packet: bytes) -> dict:
    if len(packet) < 7 or packet[:2] != ALPHA_MINI_WIFI_PACKET_HEADER:
        raise ValueError("invalid Alpha Mini BLE packet")
    declared_len = struct.unpack(">H", packet[3:5])[0]
    if declared_len + 1 > len(packet):
        raise ValueError("incomplete Alpha Mini BLE packet")
    if packet[declared_len - 1 : declared_len + 1] != ALPHA_MINI_WIFI_PACKET_TRAILER:
        raise ValueError("invalid Alpha Mini BLE trailer")
    code_mao_raw = packet[5 : declared_len - 1]
    outer = _alpha_wifi_parse_proto_fields(code_mao_raw)
    header_raw = outer.get(1, [(2, b"")])[0][1]
    body_raw = outer.get(2, [(2, b"")])[0][1]
    if not isinstance(header_raw, (bytes, bytearray)) or not isinstance(body_raw, (bytes, bytearray)):
        raise ValueError("unexpected CodeMaoMessage fields")
    header = _alpha_wifi_parse_proto_fields(bytes(header_raw))
    command_id = int(header.get(1, [(0, -1)])[0][1])
    result = {
        "channel_version": packet[2],
        "command_id": command_id,
        "header_fields": header,
        "body_hex": bytes(body_raw).hex(),
    }
    if command_id == ALPHA_MINI_HANDSHAKE_RESPONSE_CMD_ID:
        body_fields = _alpha_wifi_parse_proto_fields(bytes(body_raw))
        session_raw = body_fields.get(9, [(2, b"")])[0][1]
        result["handshake"] = {
            "is_success": bool(int(body_fields.get(1, [(0, 0)])[0][1])),
            "result_code": int(body_fields.get(2, [(0, 0)])[0][1]),
            "error_code": int(body_fields.get(8, [(0, 0)])[0][1]),
            "session_id": bytes(session_raw).decode("utf-8", errors="replace") if isinstance(session_raw, (bytes, bytearray)) else "",
        }
    elif command_id == ALPHA_MINI_WIFI_RESPONSE_CMD_ID:
        data_raw = ""
        if BindOrSwitchWifiResponse is not None:
            response = BindOrSwitchWifiResponse()
            response.ParseFromString(bytes(body_raw))
            data_raw = response.data
        else:
            body_fields = _alpha_wifi_parse_proto_fields(bytes(body_raw))
            raw_value = body_fields.get(1, [(2, b"")])[0][1]
            if isinstance(raw_value, (bytes, bytearray)):
                data_raw = bytes(raw_value).decode("utf-8", errors="replace")
        result["data_raw"] = data_raw
        try:
            result["data"] = json.loads(data_raw)
        except Exception:
            result["data"] = None
    return result


def _alpha_wifi_extract_networks(responses: list[dict]) -> list[dict]:
    found: list[dict] = []

    def walk(value):
        if isinstance(value, str):
            text = value.strip()
            if text[:1] in ("{", "["):
                try:
                    walk(json.loads(text))
                except Exception:
                    pass
            return
        if isinstance(value, list):
            for item in value:
                walk(item)
            return
        if not isinstance(value, dict):
            return
        ssid = value.get("s", value.get("ssid", value.get("SSID")))
        bssid = value.get("b", value.get("bssid", value.get("BSSID")))
        capabilities = value.get("c", value.get("capabilities", value.get("security")))
        level_raw = value.get("l", value.get("level", value.get("rssi")))
        current_raw = value.get("u", value.get("current", False))
        saved_raw = value.get("o", value.get("has_connected", value.get("saved", False)))
        try:
            level = int(level_raw) if level_raw is not None else None
        except (TypeError, ValueError):
            level = None
        current = current_raw is True or str(current_raw).strip().lower() in {"1", "true", "yes"}
        has_connected = saved_raw is True or str(saved_raw).strip().lower() in {"1", "true", "yes"}
        if ssid:
            found.append({
                "ssid": str(ssid),
                "bssid": "" if bssid is None else str(bssid),
                "capabilities": None if capabilities is None else str(capabilities),
                "level": level,
                "current": current,
                "has_connected": has_connected,
            })
        for child in value.values():
            walk(child)

    for response in responses:
        walk(response.get("data"))
    merged: dict[tuple[str, str, object], dict] = {}
    for item in found:
        key = (item["ssid"], item["bssid"], item["capabilities"])
        existing = merged.get(key)
        if existing is None:
            merged[key] = dict(item)
            continue
        old_level = existing.get("level")
        new_level = item.get("level")
        if new_level is not None and (old_level is None or new_level > old_level):
            existing["level"] = new_level
        existing["current"] = bool(existing.get("current") or item.get("current"))
        existing["has_connected"] = bool(existing.get("has_connected") or item.get("has_connected"))
    return list(merged.values())


def _alpha_wifi_choose_target(networks: list[dict], ssid: str, preferred_bssid: str | None = None) -> dict | None:
    candidates = [item for item in networks if str(item.get("ssid") or "") == str(ssid)]
    if not candidates:
        return None

    preferred_key = normalize_address(preferred_bssid) if preferred_bssid else ""
    if preferred_key:
        exact = [item for item in candidates if normalize_address(item.get("bssid")) == preferred_key]
        if exact:
            candidates = exact

    def rank(item: dict):
        level = item.get("level")
        try:
            level_value = int(level) if level is not None else -999
        except (TypeError, ValueError):
            level_value = -999
        return (
            1 if item.get("current") else 0,
            level_value,
            1 if item.get("has_connected") else 0,
        )

    return max(candidates, key=rank)


async def _alpha_ble_send_frames(client, frames: list[bytes], write_with_response: bool) -> int:
    # GATT writes with response already provide link-level flow control, so they
    # need only a short firmware pacing gap. Write-without-response stays more
    # conservative to avoid overrunning the robot's BLE receive buffer.
    default_delay = "0.01" if write_with_response else "0.025"
    delay = max(0.0, float(os.getenv("ALPHA_MINI_WIFI_FRAGMENT_DELAY", default_delay)))
    for frame in frames:
        await client.write_gatt_char(ALPHA_MINI_WIFI_PROVISION_UUID, frame, response=write_with_response)
        if delay > 0:
            await asyncio.sleep(delay)
    return len(frames)


async def _alpha_wifi_send_command(client, data: dict, send_serial: int, request_version: int, write_with_response: bool):
    return await _alpha_ble_send_frames(
        client,
        _alpha_wifi_build_frames(data, send_serial, request_version),
        write_with_response,
    )


async def _alpha_wait_response(responses: list[dict], event: asyncio.Event, start: int, predicate, timeout: float):
    deadline = time.monotonic() + timeout
    while True:
        for item in responses[start:]:
            if predicate(item):
                return item
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        try:
            await asyncio.wait_for(event.wait(), timeout=min(0.75, remaining))
            event.clear()
        except asyncio.TimeoutError:
            pass


def _windows_current_wifi() -> dict:
    """Return the Windows host Wi-Fi association used to validate the target LAN."""
    result = {"connected": False, "ssid": "", "bssid": ""}
    try:
        out = subprocess.check_output(
            ["netsh", "wlan", "show", "interfaces"],
            text=True,
            encoding="utf-8",
            errors="ignore",
        )
    except Exception as exc:
        result["error"] = str(exc)
        return result

    for raw_line in out.splitlines():
        line = raw_line.strip()
        match = re.match(r"^State\s*:\s*(.+)$", line, flags=re.IGNORECASE)
        if match:
            result["connected"] = match.group(1).strip().lower() == "connected"
            continue
        match = re.match(r"^SSID\s*:\s*(.+)$", line, flags=re.IGNORECASE)
        if match:
            result["ssid"] = match.group(1).strip()
            continue
        match = re.match(r"^(?:AP\s+)?BSSID\s*:\s*(.+)$", line, flags=re.IGNORECASE)
        if match:
            result["bssid"] = match.group(1).strip().lower()
    return result


def _tcp_reachable(host: str, port: int, timeout: float = 1.5) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def _alpha_verify_target_lan(address: str, ssid: str) -> dict:
    """Verify outcome independently of BLE by finding Alpha Mini on the target host LAN."""
    current_wifi = _windows_current_wifi()
    if not current_wifi.get("connected") or str(current_wifi.get("ssid") or "") != str(ssid):
        return {
            "verified": False,
            "method": "lan-tcp",
            "reason": "windows-host-not-on-target-ssid",
            "target_ssid": ssid,
            "current_wifi": current_wifi,
        }

    timeout = float(os.getenv("ALPHA_MINI_LAN_VERIFY_TIMEOUT", "8"))
    web_url = os.getenv("ALPHA_MINI_WEB_URL", "http://127.0.0.1:8765").rstrip("/")
    deadline = time.monotonic() + max(0.5, timeout)
    ble_state = device_state.get(normalize_address(address), {})
    ble_name = str(ble_state.get("name") or selected_devices.get(address) or "").strip()
    last_error = None

    while time.monotonic() < deadline:
        try:
            with urlopen(f"{web_url}/api/robots", timeout=2.0) as response:
                payload = json.loads(response.read().decode("utf-8", errors="replace"))
            robots = payload.get("robots", []) if isinstance(payload, dict) else []
            candidates = [
                item for item in robots
                if isinstance(item, dict)
                and item.get("alpha_mini")
                and (item.get("online") or item.get("reachable"))
            ]
            if ble_name:
                exact = [item for item in candidates if str(item.get("name") or "") == ble_name]
                if exact:
                    candidates = exact
            for item in candidates:
                host = str(item.get("ip") or item.get("address") or "").strip()
                port = int(item.get("port") or 8800)
                if host and _tcp_reachable(host, port):
                    return {
                        "verified": True,
                        "method": "lan-tcp",
                        "target_ssid": ssid,
                        "current_wifi": current_wifi,
                        "robot": {
                            "name": item.get("name"),
                            "ip": host,
                            "port": port,
                            "online": bool(item.get("online")),
                            "reachable": bool(item.get("reachable")),
                        },
                    }
        except Exception as exc:
            last_error = str(exc)
        time.sleep(0.5)

    return {
        "verified": False,
        "method": "lan-tcp",
        "reason": "alpha-mini-not-reachable-on-target-lan",
        "target_ssid": ssid,
        "current_wifi": current_wifi,
        "error": last_error,
    }


async def ble_wifi_status(address: str):
    """Read Alpha Mini Wi-Fi state with co=5 -> co=105 over a fresh BLE session."""
    if not address:
        return {"ok": False, "error": "BLE address is required"}
    if BleakClient is None:
        return {"ok": False, "error": "bleak chưa được cài"}

    requested_address = str(address).strip()
    name_hint = selected_devices.get(requested_address) or str(
        (device_state.get(normalize_address(requested_address)) or {}).get("name") or ""
    )
    device, resolved_address, resolved_name = await _resolve_ble_device(requested_address, name_hint)
    client = BleakClient(device)
    await client.connect()
    selected_devices[requested_address] = resolved_name
    selected_devices[resolved_address] = resolved_name
    state = device_state.setdefault(normalize_address(resolved_address), {"address": resolved_address})
    state.update({
        "address": resolved_address,
        "name": resolved_name or state.get("name"),
        "requested_address": requested_address,
        "gatt_connected": bool(client.is_connected),
        "last_seen": time.time(),
    })

    assembler = _AlphaWifiFragmentAssembler()
    responses: list[dict] = []
    response_event = asyncio.Event()
    request_version = int(os.getenv("ALPHA_MINI_WIFI_PROTO_VERSION", str(ALPHA_MINI_WIFI_REQUEST_VERSION)))
    send_serial = int(time.time()) & 0x7FFFFFFF
    client_uuid = f"alphamini-web-status-{uuidlib.uuid4()}"

    try:
        write_char = None
        notify_char = None
        for service in client.services:
            for char in service.characteristics:
                if normalize_uuid(char.uuid) == normalize_uuid(ALPHA_MINI_WIFI_PROVISION_UUID):
                    write_char = char
                if normalize_uuid(char.uuid) == normalize_uuid(ALPHA_MINI_WIFI_PROVISION_NOTIFY_UUID):
                    notify_char = char
        if write_char is None or notify_char is None:
            return {
                "ok": False,
                "supported": False,
                "error": "Confirmed Alpha Mini Wi-Fi GATT characteristics are not present",
                "resolved_address": resolved_address,
                "name": resolved_name,
            }
        write_with_response = "write" in list(write_char.properties)

        def on_notify(sender, data):
            raw = bytes(data)
            state.setdefault("notifications", []).append({"sender": str(sender), "data": raw.hex(), "time": time.time()})
            packet = assembler.feed(raw)
            if packet is None:
                return
            try:
                decoded = _alpha_wifi_decode_response(packet)
                responses.append(decoded)
                state["wifi_last_response"] = decoded
                response_event.set()
            except Exception as exc:
                log.warning("Alpha Mini Wi-Fi status response decode failed: %s", exc)

        await client.start_notify(ALPHA_MINI_WIFI_PROVISION_NOTIFY_UUID, on_notify)

        handshake_start = len(responses)
        response_event.clear()
        await _alpha_ble_send_frames(
            client,
            _alpha_ble_build_handshake_frames(client_uuid, send_serial),
            write_with_response,
        )
        send_serial += 1
        handshake_response = await _alpha_wait_response(
            responses,
            response_event,
            handshake_start,
            lambda item: item.get("command_id") == ALPHA_MINI_HANDSHAKE_RESPONSE_CMD_ID,
            float(os.getenv("ALPHA_MINI_BLE_HANDSHAKE_TIMEOUT", "5")),
        )
        handshake = (handshake_response or {}).get("handshake") or {}
        if handshake_response is None or not handshake.get("is_success"):
            return {
                "ok": False,
                "stage": "handshake",
                "error": "Robot did not accept BLE handshake for Wi-Fi status",
                "handshake": handshake_response,
                "resolved_address": resolved_address,
                "name": resolved_name,
                "responses": responses,
            }

        status_start = len(responses)
        response_event.clear()
        await _alpha_wifi_send_command(client, {"co": 5}, send_serial, request_version, write_with_response)
        status_response = await _alpha_wait_response(
            responses,
            response_event,
            status_start,
            lambda item: isinstance(item.get("data"), dict) and str(item["data"].get("co")) == "105",
            float(os.getenv("ALPHA_MINI_WIFI_STATUS_TIMEOUT", "8")),
        )
        status = status_response.get("data") if status_response else None
        wifi_enabled = isinstance(status, dict) and str(status.get("wio")) == "1"
        wifi_connected = isinstance(status, dict) and str(status.get("wsc")) == "1"
        # BindConfigConstants.WIFI_OK == 1, WIFI_NOT_OK == 0.
        network_ok = isinstance(status, dict) and str(status.get("cd")) == "1"
        state["wifi_status"] = {
            "time": time.time(),
            "data": status,
            "wifi_enabled": wifi_enabled,
            "wifi_connected": wifi_connected,
            "network_ok": network_ok,
        }
        return {
            "ok": status_response is not None,
            "supported": True,
            "resolved_address": resolved_address,
            "name": resolved_name,
            "wifi_status": status,
            "wifi_enabled": wifi_enabled,
            "wifi_connected": wifi_connected,
            "network_ok": network_ok,
            "handshake": handshake_response,
            "status_response": status_response,
            "responses": responses,
            "error": None if status_response is not None else "Timed out waiting for co=105 Wi-Fi status",
        }
    finally:
        try:
            if client.is_connected:
                await client.stop_notify(ALPHA_MINI_WIFI_PROVISION_NOTIFY_UUID)
        except Exception:
            pass
        try:
            if client.is_connected:
                await client.disconnect()
        except Exception:
            pass


async def ble_wifi_scan(address: str, name_hint: str | None = None):
    """Return the Wi-Fi list scanned by the Alpha Mini itself over BLE.

    The Windows host Wi-Fi scan is useful for UI hints, but the robot firmware
    associates using the robot-side BSSID/capability tuple. This routine runs
    the same MainApp network-setting handshake used by provisioning and returns
    the authoritative list before any credentials are sent.
    """
    if not address:
        return {"ok": False, "error": "BLE address is required"}
    if BleakClient is None or BleakScanner is None:
        return {"ok": False, "error": "bleak chưa được cài"}

    requested_address = str(address).strip()
    resolved_hint = str(name_hint or selected_devices.get(requested_address) or (
        device_state.get(normalize_address(requested_address)) or {}
    ).get("name") or "").strip()
    device, resolved_address, resolved_name = await _resolve_ble_device(requested_address, resolved_hint)
    client = BleakClient(device)
    await client.connect()

    assembler = _AlphaWifiFragmentAssembler()
    responses: list[dict] = []
    response_event = asyncio.Event()
    request_version = int(os.getenv("ALPHA_MINI_WIFI_PROTO_VERSION", str(ALPHA_MINI_WIFI_REQUEST_VERSION)))
    send_serial = int(time.time()) & 0x7FFFFFFF
    client_uuid = f"alphamini-web-scan-{uuidlib.uuid4()}"
    state = device_state.setdefault(normalize_address(resolved_address), {"address": resolved_address})
    state.update({
        "address": resolved_address,
        "name": resolved_name or resolved_hint or state.get("name"),
        "requested_address": requested_address,
        "gatt_connected": bool(client.is_connected),
        "last_seen": time.time(),
    })
    selected_devices[requested_address] = resolved_name or resolved_hint
    selected_devices[resolved_address] = resolved_name or resolved_hint

    try:
        write_char = None
        notify_char = None
        for service in client.services:
            for char in service.characteristics:
                if normalize_uuid(char.uuid) == normalize_uuid(ALPHA_MINI_WIFI_PROVISION_UUID):
                    write_char = char
                if normalize_uuid(char.uuid) == normalize_uuid(ALPHA_MINI_WIFI_PROVISION_NOTIFY_UUID):
                    notify_char = char
        if write_char is None or notify_char is None:
            return {
                "ok": False,
                "supported": False,
                "stage": "gatt",
                "error": "Confirmed Alpha Mini Wi-Fi GATT characteristics are not present",
                "resolved_address": resolved_address,
                "name": resolved_name,
            }
        write_with_response = "write" in list(write_char.properties)

        def on_notify(sender, data):
            raw = bytes(data)
            state.setdefault("notifications", []).append({"sender": str(sender), "data": raw.hex(), "time": time.time()})
            packet = assembler.feed(raw)
            if packet is None:
                return
            try:
                decoded = _alpha_wifi_decode_response(packet)
                responses.append(decoded)
                state["wifi_last_response"] = decoded
                response_event.set()
            except Exception as exc:
                log.warning("Alpha Mini robot-side Wi-Fi scan response decode failed: %s", exc)

        await client.start_notify(ALPHA_MINI_WIFI_PROVISION_NOTIFY_UUID, on_notify)

        handshake_start = len(responses)
        response_event.clear()
        await _alpha_ble_send_frames(
            client,
            _alpha_ble_build_handshake_frames(client_uuid, send_serial),
            write_with_response,
        )
        send_serial += 1
        handshake_response = await _alpha_wait_response(
            responses,
            response_event,
            handshake_start,
            lambda item: item.get("command_id") == ALPHA_MINI_HANDSHAKE_RESPONSE_CMD_ID,
            float(os.getenv("ALPHA_MINI_BLE_HANDSHAKE_TIMEOUT", "5")),
        )
        handshake = (handshake_response or {}).get("handshake") or {}
        if handshake_response is None or not handshake.get("is_success"):
            return {
                "ok": False,
                "supported": True,
                "stage": "handshake",
                "error": "Robot did not accept BLE handshake for robot-side Wi-Fi scan",
                "handshake": handshake_response,
                "resolved_address": resolved_address,
                "name": resolved_name,
            }

        start_index = len(responses)
        response_event.clear()
        await _alpha_wifi_send_command(client, {"co": 4}, send_serial, request_version, write_with_response)
        send_serial += 1
        start_ack = await _alpha_wait_response(
            responses,
            response_event,
            start_index,
            lambda item: isinstance(item.get("data"), dict) and str(item["data"].get("co")) == "104",
            float(os.getenv("ALPHA_MINI_WIFI_START_TIMEOUT", "5")),
        )
        if start_ack is None:
            return {
                "ok": False,
                "supported": True,
                "stage": "start-network-config",
                "error": "Robot did not acknowledge co=4 with co=104",
                "responses": responses,
                "resolved_address": resolved_address,
                "name": resolved_name,
            }

        # cd!=0 means a network-setting skill was already active. The current
        # BLE holder can still request the scan list, which is the safest way to
        # recover from an interrupted provisioning attempt without credentials.
        start_code = str((start_ack.get("data") or {}).get("cd", "0"))
        list_start = len(responses)
        response_event.clear()
        await _alpha_wifi_send_command(client, {"co": 1}, send_serial, request_version, write_with_response)
        send_serial += 1

        list_timeout = float(os.getenv("ALPHA_MINI_WIFI_LIST_TIMEOUT", "8"))
        deadline = time.monotonic() + list_timeout
        networks: list[dict] = []
        last_count = -1
        stable_rounds = 0
        while time.monotonic() < deadline:
            networks = _alpha_wifi_extract_networks(responses[list_start:])
            if networks:
                if len(networks) == last_count:
                    stable_rounds += 1
                else:
                    stable_rounds = 0
                    last_count = len(networks)
                if stable_rounds >= 1:
                    break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                await asyncio.wait_for(response_event.wait(), timeout=min(0.75, remaining))
                response_event.clear()
            except asyncio.TimeoutError:
                pass

        stop_index = len(responses)
        response_event.clear()
        try:
            await _alpha_wifi_send_command(client, {"co": 10}, send_serial, request_version, write_with_response)
            await _alpha_wait_response(
                responses,
                response_event,
                stop_index,
                lambda item: isinstance(item.get("data"), dict) and str(item["data"].get("co")) == "110",
                float(os.getenv("ALPHA_MINI_WIFI_STOP_LIST_TIMEOUT", "3")),
            )
        except Exception:
            pass

        networks.sort(key=lambda item: (
            not bool(item.get("current")),
            -(int(item.get("level")) if item.get("level") is not None else -999),
            str(item.get("ssid") or ""),
        ))
        state["wifi_robot_scan"] = {"time": time.time(), "networks": networks}
        return {
            "ok": bool(networks),
            "supported": True,
            "stage": "complete" if networks else "robot-wifi-scan",
            "resolved_address": resolved_address,
            "name": resolved_name,
            "start_code": start_code,
            "networks": networks,
            "responses": responses,
            "error": None if networks else "Robot Wi-Fi scan returned no networks",
        }
    finally:
        try:
            if client.is_connected:
                await client.stop_notify(ALPHA_MINI_WIFI_PROVISION_NOTIFY_UUID)
        except Exception:
            pass
        try:
            if client.is_connected:
                await client.disconnect()
        except Exception:
            pass


async def ble_wifi_config(
    address: str,
    uuid: str | None,
    ssid: str,
    password: str,
    bssid: str | None = None,
    capabilities: str | None = None,
    verify: str = "1",
    name_hint: str | None = None,
):
    """Provision Wi-Fi using the protocol implemented by Alpha Mini MainApp.

    MainApp does not accept raw {ssid,password}. It expects BindOrSwitchWifiRequest
    inside CodeMaoMessage, then MiniBleProto framing and 16-byte BLE fragments.
    Standalone provisioning also requires the robot-side Wi-Fi record (BSSID and
    capabilities), so the bridge starts the network-setting flow and requests the
    robot's own Wi-Fi list before sending co=2 credentials.
    """
    if not address:
        return {"ok": False, "error": "BLE address is required"}
    if not ssid:
        return {"ok": False, "error": "SSID is required"}
    if len(ssid.encode("utf-8")) > 128 or len(password.encode("utf-8")) > 256:
        return {"ok": False, "error": "SSID/password too long"}
    if uuid and normalize_uuid(uuid) != normalize_uuid(ALPHA_MINI_WIFI_PROVISION_UUID):
        log.warning("Ignoring caller-selected Wi-Fi UUID %s; using confirmed Alpha Mini UUID %s", uuid, ALPHA_MINI_WIFI_PROVISION_UUID)

    requested_address = str(address).strip()
    name_hint = str(name_hint or selected_devices.get(requested_address) or (
        device_state.get(normalize_address(requested_address)) or {}
    ).get("name") or "").strip()
    device, resolved_address, resolved_name = await _resolve_ble_device(requested_address, name_hint)
    client = BleakClient(device)
    await client.connect()
    address = resolved_address
    selected_devices[requested_address] = resolved_name
    selected_devices[resolved_address] = resolved_name
    state = device_state.setdefault(normalize_address(resolved_address), {"address": resolved_address})
    state.update({
        "address": resolved_address,
        "name": resolved_name or state.get("name"),
        "requested_address": requested_address,
        "gatt_connected": bool(client.is_connected),
        "last_seen": time.time(),
    })

    write_char = None
    notify_char = None
    service_uuid = None
    writable = []
    for service in client.services:
        for char in service.characteristics:
            props = list(char.properties)
            if "write" in props or "write-without-response" in props:
                writable.append({"uuid": str(char.uuid), "properties": props, "service_uuid": str(service.uuid)})
            if normalize_uuid(char.uuid) == normalize_uuid(ALPHA_MINI_WIFI_PROVISION_UUID):
                write_char = char
                service_uuid = str(service.uuid)
            if normalize_uuid(char.uuid) == normalize_uuid(ALPHA_MINI_WIFI_PROVISION_NOTIFY_UUID):
                notify_char = char

    if write_char is None or notify_char is None:
        return {
            "ok": False,
            "supported": False,
            "error": "Confirmed Alpha Mini Wi-Fi GATT characteristics are not present",
            "write_uuid": ALPHA_MINI_WIFI_PROVISION_UUID,
            "notify_uuid": ALPHA_MINI_WIFI_PROVISION_NOTIFY_UUID,
            "writable_characteristics": writable,
        }

    write_properties = list(write_char.properties)
    write_with_response = "write" in write_properties
    request_version = int(os.getenv("ALPHA_MINI_WIFI_PROTO_VERSION", str(ALPHA_MINI_WIFI_REQUEST_VERSION)))
    assembler = _AlphaWifiFragmentAssembler()
    responses: list[dict] = []
    response_event = asyncio.Event()
    state = device_state.setdefault(normalize_address(address), {"address": address})

    def on_notify(sender, data):
        raw = bytes(data)
        state.setdefault("notifications", []).append({"sender": str(sender), "data": raw.hex(), "time": time.time()})
        packet = assembler.feed(raw)
        if packet is None:
            return
        try:
            decoded = _alpha_wifi_decode_response(packet)
            responses.append(decoded)
            state["wifi_last_response"] = decoded
            response_event.set()
        except Exception as exc:
            log.warning("Alpha Mini Wi-Fi response decode failed: %s", exc)

    await client.start_notify(ALPHA_MINI_WIFI_PROVISION_NOTIFY_UUID, on_notify)
    send_serial = int(time.time()) & 0x7FFFFFFF
    client_uuid = f"alphamini-web-{uuidlib.uuid4()}"
    target = None
    network_list: list[dict] = []
    handshake_frames = 0
    credential_frames = 0
    try:
        # BleServer rejects every non-zero command until commandId=0 handshake creates currentHolder.
        handshake_start = len(responses)
        response_event.clear()
        handshake_frames = await _alpha_ble_send_frames(
            client,
            _alpha_ble_build_handshake_frames(client_uuid, send_serial),
            write_with_response,
        )
        send_serial += 1
        handshake_response = await _alpha_wait_response(
            responses,
            response_event,
            handshake_start,
            lambda item: item.get("command_id") == ALPHA_MINI_HANDSHAKE_RESPONSE_CMD_ID,
            float(os.getenv("ALPHA_MINI_BLE_HANDSHAKE_TIMEOUT", "5")),
        )
        if handshake_response is None:
            return {
                "ok": False,
                "supported": True,
                "stage": "handshake",
                "error": "Robot did not return BLE handshake response (cmd=1000)",
                "responses": responses,
            }
        handshake = handshake_response.get("handshake") or {}
        if not handshake.get("is_success"):
            return {
                "ok": False,
                "supported": True,
                "stage": "handshake",
                "error": f"Robot rejected BLE handshake (errorCode={handshake.get('error_code')})",
                "handshake": handshake_response,
            }
        state["wifi_handshake"] = {"client_uuid": client_uuid, "response": handshake_response, "time": time.time()}

        # MainApp flow: co=4 starts network-setting; co=1 requests/resumes robot-side Wi-Fi list.
        start_index = len(responses)
        response_event.clear()
        await _alpha_wifi_send_command(client, {"co": 4}, send_serial, request_version, write_with_response)
        send_serial += 1
        start_ack = await _alpha_wait_response(
            responses,
            response_event,
            start_index,
            lambda item: isinstance(item.get("data"), dict) and str(item["data"].get("co")) == "104",
            float(os.getenv("ALPHA_MINI_WIFI_START_TIMEOUT", "5")),
        )
        if start_ack is None:
            return {
                "ok": False,
                "supported": True,
                "stage": "start-network-config",
                "error": "Robot did not acknowledge co=4 with co=104",
                "responses": responses,
            }
        if str((start_ack.get("data") or {}).get("cd", "0")) != "0":
            return {
                "ok": False,
                "supported": True,
                "stage": "start-network-config",
                "error": "Robot is already in network-setting mode from another client",
                "robot_response": start_ack,
            }

        response_event.clear()
        await _alpha_wifi_send_command(client, {"co": 1}, send_serial, request_version, write_with_response)
        send_serial += 1

        list_timeout = float(os.getenv("ALPHA_MINI_WIFI_LIST_TIMEOUT", "8"))
        deadline = time.monotonic() + list_timeout
        while time.monotonic() < deadline:
            network_list = _alpha_wifi_extract_networks(responses)
            target = _alpha_wifi_choose_target(network_list, ssid, bssid)
            if target and target.get("bssid") and target.get("capabilities") is not None:
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                await asyncio.wait_for(response_event.wait(), timeout=min(0.75, remaining))
                response_event.clear()
            except asyncio.TimeoutError:
                pass

        # The firmware pins WifiConfiguration.BSSID, so robot-side scan data is
        # authoritative. A stale host/client BSSID can force a failed roam and ec=13.
        selected_bssid = str((target or {}).get("bssid") or bssid or "").strip()
        selected_capabilities = (target or {}).get("capabilities")
        if selected_capabilities is None:
            selected_capabilities = capabilities
        if not selected_bssid or selected_capabilities is None:
            try:
                await _alpha_wifi_send_command(client, {"co": 10}, send_serial, request_version, write_with_response)
            except Exception:
                pass
            return {
                "ok": False,
                "supported": True,
                "stage": "robot-wifi-scan",
                "error": f"Robot Wi-Fi scan did not return BSSID/capabilities for SSID {ssid!r}",
                "networks": network_list,
                "responses": responses,
                "protocol": "handshake + BindOrSwitchWifi + CodeMaoMessage + MiniBleProto",
            }

        # Stop robot-side Wi-Fi scanning before association. The real robot kept
        # emitting co=101 after credentials when this step was missing.
        stop_index = len(responses)
        response_event.clear()
        await _alpha_wifi_send_command(client, {"co": 10}, send_serial, request_version, write_with_response)
        send_serial += 1
        stop_ack = await _alpha_wait_response(
            responses,
            response_event,
            stop_index,
            lambda item: isinstance(item.get("data"), dict) and str(item["data"].get("co")) == "110",
            float(os.getenv("ALPHA_MINI_WIFI_STOP_LIST_TIMEOUT", "3")),
        )
        state["wifi_stop_list_ack"] = stop_ack
        await asyncio.sleep(float(os.getenv("ALPHA_MINI_WIFI_AFTER_STOP_DELAY", "0.2")))
        credential = {
            "co": 2,
            "s": ssid,
            "b": selected_bssid,
            "p": password,
            "c": str(selected_capabilities),
            "v": str(verify or "0"),
        }
        response_start = len(responses)
        response_event.clear()
        credential_frames = await _alpha_wifi_send_command(client, credential, send_serial, request_version, write_with_response)
        send_serial += 1

        response_timeout = float(os.getenv("ALPHA_MINI_WIFI_RESPONSE_TIMEOUT", "20"))
        terminal_response = await _alpha_wait_response(
            responses,
            response_event,
            response_start,
            lambda item: isinstance(item.get("data"), dict) and str(item["data"].get("co")) in {"102", "-1"},
            response_timeout,
        )
        final_responses = responses[response_start:]
        terminal_data = terminal_response.get("data") if terminal_response else None
        verified = isinstance(terminal_data, dict) and str(terminal_data.get("co")) == "102"
        error_code = terminal_data.get("ec") if isinstance(terminal_data, dict) and str(terminal_data.get("co")) == "-1" else None
        wifi_status_response = None
        wifi_status = None
        wifi_link_connected = None
        wifi_enabled = None
        wifi_network_ok = None
        if verified:
            # Independently confirm the robot-side Wi-Fi link after co=102.
            # co=5 -> co=105 exposes wio (Wi-Fi enabled), wsc (Wi-Fi connected)
            # and cd (WIFI_OK=1 / WIFI_NOT_OK=0). Poll briefly because the Android
            # Wi-Fi broadcast state can lag the co=102 acknowledgement.
            await asyncio.sleep(float(os.getenv("ALPHA_MINI_WIFI_STATUS_DELAY", "0.5")))
            status_attempts = max(1, int(os.getenv("ALPHA_MINI_WIFI_STATUS_ATTEMPTS", "6")))
            status_interval = max(0.0, float(os.getenv("ALPHA_MINI_WIFI_STATUS_INTERVAL", "0.45")))
            per_status_timeout = max(0.5, float(os.getenv("ALPHA_MINI_WIFI_STATUS_TIMEOUT", "4")))
            for status_attempt in range(status_attempts):
                status_index = len(responses)
                response_event.clear()
                await _alpha_wifi_send_command(client, {"co": 5}, send_serial, request_version, write_with_response)
                send_serial += 1
                wifi_status_response = await _alpha_wait_response(
                    responses,
                    response_event,
                    status_index,
                    lambda item: isinstance(item.get("data"), dict) and str(item["data"].get("co")) == "105",
                    per_status_timeout,
                )
                if wifi_status_response is not None:
                    wifi_status = wifi_status_response.get("data")
                    if isinstance(wifi_status, dict):
                        wifi_enabled = str(wifi_status.get("wio")) == "1"
                        wifi_link_connected = str(wifi_status.get("wsc")) == "1"
                        wifi_network_ok = str(wifi_status.get("cd")) == "1"
                        if wifi_link_connected:
                            break
                if status_attempt + 1 < status_attempts and status_interval > 0:
                    await asyncio.sleep(status_interval)
        error_messages = {
            0: "Robot failed to connect to Wi-Fi",
            1: "Wi-Fi password validation failed",
            2: "Robot connected to Wi-Fi but network ping failed",
            3: "Robot cloud/TVS login failed",
            4: "Wi-Fi connection timed out",
            5: "Robot reports an already-connected state",
            6: "Robot TVS service error",
            11: "Wi-Fi requires unsupported authentication",
            12: "Wi-Fi connected but cannot access the Internet",
            13: "Wi-Fi cannot be connected",
            14: "Another device owns the BLE/network configuration session",
        }
        try:
            normalized_error_code = int(error_code) if error_code is not None else None
        except (TypeError, ValueError):
            normalized_error_code = None
        wifi_status_received = isinstance(wifi_status, dict)
        wifi_status_disconnected = bool(verified and wifi_status_received and wifi_link_connected is False)
        ble_provision_confirmed = bool(verified and not wifi_status_disconnected)

        lan_verification = None
        verified_by_lan = False
        if not ble_provision_confirmed:
            lan_verification = await asyncio.to_thread(_alpha_verify_target_lan, address, ssid)
            verified_by_lan = bool(lan_verification.get("verified"))
        # A positive LAN probe must not mask an explicit Wi-Fi association failure.
        # ec=13 can leave the previous LAN session alive briefly before disconnecting.
        # Likewise, an explicit co=105 wsc=0 is robot-side evidence that the Wi-Fi
        # link is down and must not be overridden by a transient/stale LAN socket.
        # LAN fallback is authoritative only for BLE timeout or post-association
        # Internet/cloud/already-connected conditions.
        lan_override_error_codes = {2, 3, 5, 6, 12}
        lan_can_confirm = verified_by_lan and not wifi_status_disconnected and (
            normalized_error_code is None or normalized_error_code in lan_override_error_codes
        )
        overall_verified = ble_provision_confirmed or lan_can_confirm

        if overall_verified:
            error_text = None
        elif wifi_status_disconnected:
            error_text = "Robot returned co=102 but co=105 reports wsc=0 (Wi-Fi link is not connected)"
        elif normalized_error_code is not None:
            error_text = error_messages.get(normalized_error_code, f"Robot returned Wi-Fi error code {normalized_error_code}")
        else:
            error_text = "Timed out waiting for robot Wi-Fi result (expected co=102 success or co=-1 error)"

        if verified and wifi_link_connected is True:
            verification_text = "Robot returned co=102 and co=105 confirms wsc=1 (Wi-Fi link connected)"
        elif verified and wifi_status is None:
            verification_text = "Robot returned co=102; co=105 status was not available before BLE session closed"
        elif wifi_status_disconnected:
            verification_text = "Robot returned co=102, but repeated co=105 status still reports wsc=0"
        elif lan_can_confirm:
            robot_lan = (lan_verification or {}).get("robot") or {}
            verification_text = f"Robot reachable on target LAN at {robot_lan.get('ip')}:{robot_lan.get('port', 8800)}"
        elif verified_by_lan and normalized_error_code is not None:
            verification_text = f"LAN was reachable transiently, but BLE error ec={normalized_error_code} is authoritative for Wi-Fi association"
        else:
            verification_text = "No confirmed robot Wi-Fi link and target-LAN verification failed"

        state["wifi_last_provision"] = {
            "ssid": ssid,
            "bssid": selected_bssid,
            "time": time.time(),
            "verified_by_ble": verified,
            "verified_by_lan": verified_by_lan,
            "wifi_status": wifi_status,
            "wifi_enabled": wifi_enabled,
            "wifi_link_connected": wifi_link_connected,
            "wifi_network_ok": wifi_network_ok,
            "error_code": normalized_error_code,
            "lan_verification": lan_verification,
        }
        return {
            "ok": overall_verified,
            "supported": True,
            "stage": "complete" if overall_verified else "connect-wifi",
            "service_uuid": service_uuid,
            "write_uuid": ALPHA_MINI_WIFI_PROVISION_UUID,
            "notify_uuid": ALPHA_MINI_WIFI_PROVISION_NOTIFY_UUID,
            "request_version": request_version,
            "channel_version": ALPHA_MINI_WIFI_CHANNEL_VERSION,
            "handshake_frames": handshake_frames,
            "payload_sent": True,
            "fragment_count": credential_frames,
            "robot_network": {"ssid": ssid, "bssid": selected_bssid, "capabilities": str(selected_capabilities)},
            "robot_responses": final_responses,
            "terminal_response": terminal_response,
            "wifi_status_response": wifi_status_response,
            "wifi_status": wifi_status,
            "wifi_enabled": wifi_enabled,
            "wifi_link_connected": wifi_link_connected,
            "wifi_network_ok": wifi_network_ok,
            "verified_by_ble": verified,
            "verified_by_lan": verified_by_lan,
            "lan_verification": lan_verification,
            "error_code": normalized_error_code,
            "error": error_text,
            "verification": verification_text,
        }
    finally:
        try:
            if client.is_connected:
                await client.stop_notify(ALPHA_MINI_WIFI_PROVISION_NOTIFY_UUID)
        except Exception:
            pass
        try:
            if client.is_connected:
                await client.disconnect()
        except Exception:
            pass


async def _release_cached_ble_identity(address: str, name_hint: str | None = None) -> None:
    """Best-effort cleanup of stale persistent BLE clients before provisioning."""
    requested_key = normalize_address(address)
    wanted_name = str(name_hint or "").strip()
    for cached_address, cached_client in list(connected_devices.items()):
        state = device_state.get(normalize_address(cached_address)) or {}
        cached_name = str(state.get("name") or selected_devices.get(cached_address) or "").strip()
        same_identity = normalize_address(cached_address) == requested_key or (wanted_name and cached_name == wanted_name)
        if not same_identity:
            continue
        try:
            if cached_client.is_connected:
                await cached_client.disconnect()
        except Exception:
            pass
        connected_devices.pop(cached_address, None)
    await asyncio.sleep(0.2)


async def ble_wifi_config_resilient(
    address: str,
    uuid: str | None,
    ssid: str,
    password: str,
    bssid: str | None = None,
    capabilities: str | None = None,
    verify: str = "1",
    name_hint: str | None = None,
):
    """Provision with bounded recovery for transient Windows/Bleak failures.

    Each attempt starts from fresh BLE discovery. The robot-side Wi-Fi scan and
    credential write remain in one ble_wifi_config session so BSSID/security
    cannot become stale between web requests.
    """
    attempts = max(1, min(4, int(os.getenv("ALPHA_MINI_WIFI_PROVISION_ATTEMPTS", "3"))))
    retry_delay = max(0.2, float(os.getenv("ALPHA_MINI_WIFI_PROVISION_RETRY_DELAY", "0.6")))
    last_result: dict | None = None
    transient_stages = {"gatt", "handshake", "start-network-config", "provision"}
    transient_markers = (
        "unreachable",
        "could not get gatt services",
        "device not found",
        "not connected",
        "connection failed",
        "handshake",
        "another client",
        "network-setting mode",
    )

    requested_address = str(address or "").strip()
    resolved_name = str(name_hint or selected_devices.get(requested_address) or "").strip()
    for attempt in range(1, attempts + 1):
        try:
            await _release_cached_ble_identity(requested_address, resolved_name)
            result = await ble_wifi_config(
                requested_address,
                uuid,
                ssid,
                password,
                bssid,
                capabilities,
                verify,
                resolved_name or None,
            )
            result["attempt"] = attempt
            result["attempts_allowed"] = attempts
            last_result = result
            if result.get("ok"):
                return result

            error_text = str(result.get("error") or "").lower()
            stage = str(result.get("stage") or "").lower()
            transient = stage in transient_stages and any(marker in error_text for marker in transient_markers)
            if not transient:
                return result
        except Exception as exc:
            error_text = f"{type(exc).__name__}: {exc}"
            last_result = {
                "ok": False,
                "stage": "provision",
                "error": error_text,
                "attempt": attempt,
                "attempts_allowed": attempts,
            }
            transient = any(marker in error_text.lower() for marker in transient_markers)
            if not transient:
                return last_result

        if attempt < attempts:
            await asyncio.sleep(retry_delay * attempt)
            requested_address = str((last_result or {}).get("resolved_address") or requested_address)

    return last_result or {"ok": False, "stage": "provision", "error": "Wi-Fi provisioning failed"}


def scan_wifi_24():
    import subprocess
    import re
    try:
        out = subprocess.check_output(["netsh", "wlan", "show", "networks", "mode=bssid"], text=True, encoding="utf-8", errors="ignore")
    except Exception as exc:
        return {"networks": [], "error": str(exc)}
    networks, current = [], None
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("SSID "):
            ssid = line.split(":", 1)[-1].strip()
            if ssid:
                current = {"ssid": ssid, "signal": 0, "band": "unknown"}
        elif current and "Signal" in line:
            m = re.search(r"(\d+)%", line)
            if m:
                current["signal"] = int(m.group(1))
        elif current and "Channel" in line:
            m = re.search(r"(\d+)", line)
            if m:
                ch = int(m.group(1))
                current["band"] = "2.4GHz" if ch <= 14 else "5GHz"
                if current["band"] == "2.4GHz":
                    networks.append(current)
                current = None
    return {"networks": networks}


def _address_from_path(path: str, prefix: str) -> str | None:
    if not path.startswith(prefix):
        return None
    value = path[len(prefix):].strip("/")
    return unquote(value) or None


class Handler(BaseHTTPRequestHandler):
    server_version = "AlphaMiniWindowsBLE/2.0"

    def _json(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "http://127.0.0.1:8765")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/health"):
            return self._json(200, {"ok": True, "service": "windows-ble-shared", "status": "running", "backend": "bleak-windows", "endpoints": ["GET /scan", "GET /status", "GET /gatt/{address}", "GET /battery/{address}", "GET /api/health", "GET /api/status", "POST /api/scan"]})
        if path == "/api/health":
            return self._json(200, {"ok": True, "service": "windows-ble-shared", "backend": "bleak-windows", "bleak": BleakScanner is not None})
        if path in ("/scan", "/api/scan"):
            try:
                devices = _run_ble_serial(scan_ble())
                return self._json(200, {"devices": devices, "backend": "windows", "scanner_backend": "bleak", **last_scan_metadata})
            except Exception as exc:
                return self._json(503, {"devices": [], "backend": "windows", "scanner_backend": "bleak", "scan_error": str(exc)})
        if path in ("/status", "/api/status", "/api/devices"):
            try:
                inventory = _run_ble_serial(connected_inventory())
                devices = inventory.get("devices", [])
                active = next((d for d in devices if d.get("gatt_connected")), next(iter(devices), None))
                battery_data = (active or {}).get("battery_data") or {}
                return self._json(200, {
                    "ok": True,
                    "available": BleakScanner is not None,
                    "bridge": True,
                    "backend": "windows",
                    "system_connected": bool(active and active.get("system_connected")),
                    "connected": bool(active and active.get("gatt_connected")),
                    "device": ({"name": active.get("name"), "address": active.get("address"), "last_seen": active.get("last_seen")} if active else None),
                    "battery": {
                        "overall": battery_data.get("overall") if battery_data else (active or {}).get("battery"),
                        "left": battery_data.get("left") if battery_data else None,
                        "right": battery_data.get("right") if battery_data else None,
                        "case": battery_data.get("case") if battery_data else None,
                    },
                    "source": battery_data.get("source", {}) if battery_data else {"overall": (active or {}).get("battery_source")},
                    "capabilities": {"standard_battery_service": bool(battery_data.get("overall") is not None) if battery_data else False},
                    "services": (active or {}).get("services", []),
                    "characteristics": (active or {}).get("characteristics", []),
                    "devices": devices,
                    "last_update": inventory.get("timestamp"),
                    "message": (active or {}).get("error") or "Windows BLE layer operational",
                })
            except Exception as exc:
                return self._json(503, {"ok": False, "error_code": "inventory_failed", "error": f"{type(exc).__name__}: {exc}"})
        address = _address_from_path(path, "/gatt/")
        if address:
            try:
                return self._json(200, _run_ble_serial(inspect_ble_device(address)))
            except Exception as exc:
                return self._json(503, {"ok": False, "address": address, "error": str(exc)})
        address = _address_from_path(path, "/battery/")
        if address:
            try:
                return self._json(200, _run_ble_serial(read_battery(address)))
            except Exception as exc:
                return self._json(503, {"ok": False, "address": address, "error": str(exc)})
        if path == "/api/wifi/scan":
            return self._json(200, scan_wifi_24())
        return self._json(404, {"error": "Không tìm thấy endpoint", "path": path})

    def do_POST(self):
        path = urlparse(self.path).path
        if path in ("/api/scan", "/api/bluetooth/scan"):
            try:
                devices = _run_ble_serial(scan_ble())
                return self._json(200, {"devices": devices, "provisioning_supported": True, "backend": "windows"})
            except Exception as exc:
                return self._json(200, {"devices": [], "provisioning_supported": True, "backend": "windows", "scan_error": str(exc), "hint": "Check Windows Bluetooth permission, adapter and Bleak"})
        if path == "/api/device/connect":
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
            return self._json(200, _run_ble_serial(connect_ble_device(payload["address"])))
        if path == "/api/device/disconnect":
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
            return self._json(200, _run_ble_serial(ble_disconnect(payload["address"])))
        if path == "/api/device/services":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
                return self._json(200, _run_ble_serial(inspect_ble_device(payload.get("address"))))
            except Exception as exc:
                log.exception("BLE service inspect failed")
                return self._json(500, {"error": str(exc)})
        if path == "/api/device/read":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
                return self._json(200, _run_ble_serial(ble_read(payload["address"], payload["uuid"])))
            except Exception as exc:
                log.exception("BLE characteristic read failed")
                return self._json(500, {"error": str(exc)})
        if path == "/api/device/subscribe":
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
            return self._json(200, _run_ble_serial(ble_subscribe(payload["address"], payload["uuid"])))
        if path == "/api/device/wifi-status":
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
            return self._json(200, _run_ble_serial(ble_wifi_status(payload["address"])))
        if path == "/api/device/wifi-scan":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
                return self._json(200, _run_ble_serial(ble_wifi_scan(
                    payload.get("address", ""),
                    payload.get("name"),
                )))
            except Exception as exc:
                log.exception("Robot-side Wi-Fi scan failed")
                return self._json(200, {"ok": False, "stage": "robot-wifi-scan", "error": f"{type(exc).__name__}: {exc}"})
        if path == "/api/device/wifi-config":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
                return self._json(200, _run_ble_serial(ble_wifi_config_resilient(
                    payload.get("address", ""),
                    payload.get("uuid"),
                    payload.get("ssid", ""),
                    payload.get("password", ""),
                    payload.get("bssid"),
                    payload.get("capabilities"),
                    str(payload.get("verify", "1")),
                    payload.get("name"),
                )))
            except Exception as exc:
                log.exception("Robot Wi-Fi provisioning failed")
                return self._json(200, {"ok": False, "stage": "provision", "error": f"{type(exc).__name__}: {exc}"})
        if path == "/api/wifi/scan":
            return self._json(200, scan_wifi_24())
        return self._json(404, {"error": "Không tìm thấy endpoint", "path": path})

    def log_message(self, fmt, *args):
        log.info("%s - %s", self.address_string(), fmt % args)


def main():
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    log.info("Windows BLE bridge: http://%s:%d", HOST, PORT)
    log.info("Backend: Bleak native Windows Bluetooth; shared Alpha Mini + Vention E07 layer")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
