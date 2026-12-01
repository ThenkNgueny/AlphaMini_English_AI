from pathlib import Path
p=Path(r"D:\KB\english-robot-rag\alphamini-web\backend\workers\windows_alpha_worker.py")
s=p.read_text(encoding="utf-8")
anchor='settings_lock = threading.Lock()\nspeech_lock = threading.Lock()\n'
helper=r'''settings_lock = threading.Lock()
speech_lock = threading.Lock()


def _pb_varint(value: int) -> bytes:
    out = bytearray()
    value = int(value)
    while value > 0x7f:
        out.append((value & 0x7f) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _pb_string(field: int, value: str) -> bytes:
    raw = str(value).encode("utf-8")
    return _pb_varint((field << 3) | 2) + _pb_varint(len(raw)) + raw


def _pb_int(field: int, value: int) -> bytes:
    return _pb_varint((field << 3) | 0) + _pb_varint(value)


def _pb_decode(data: bytes) -> dict[int, object]:
    def read_varint(pos):
        value = 0; shift = 0
        while pos < len(data):
            b = data[pos]; pos += 1; value |= (b & 0x7f) << shift
            if not (b & 0x80): return value, pos
            shift += 7
        raise ValueError("truncated protobuf varint")
    fields = {}
    pos = 0
    while pos < len(data):
        key, pos = read_varint(pos); field = key >> 3; wire = key & 7
        if wire == 0:
            value, pos = read_varint(pos); fields[field] = value
        elif wire == 2:
            size, pos = read_varint(pos); raw = data[pos:pos+size]; pos += size
            try: fields[field] = raw.decode("utf-8")
            except UnicodeDecodeError: fields[field] = raw
        else:
            raise ValueError(f"unsupported protobuf wire type {wire}")
    return fields


class _RawProtoMessage:
    def __init__(self, payload: bytes): self.payload = payload
    def SerializeToString(self): return self.payload


async def _camera_room_request(platform="alphamini-web", version=1):
    payload = _pb_string(1, platform) + _pb_int(2, version)
    message = await sdk.websocket.send_msg_response_cmd(109, 1109, _RawProtoMessage(payload), 23)
    if message is None:
        raise TimeoutError("Alpha Mini did not return camera response CMD 1109")
    fields = _pb_decode(bytes(message.bodyData))
    return {
        "room_number": str(fields.get(1) or ""),
        "channel_key": str(fields.get(2) or ""),
        "result_code": int(fields.get(3) or 0),
        "error_msg": str(fields.get(4) or ""),
        "response_command": int(message.header.command),
    }
'''
if '_camera_room_request' not in s:s=s.replace(anchor,helper)
old='''        if path == "/api/camera/start":
            length = int(self.headers.get("Content-Length", 0))
            if length:
                self.rfile.read(length)
            with lock:
                connected = bool(state.get("connected"))
            if not connected:
                return self.send_json(409, {"ok": False, "state": "offline", "stream_ready": False, "error": "Robot is not connected"})
            return self.send_json(501, {
                "ok": False,
                "state": "adapter-pending",
                "stream_ready": False,
                "transport": "agora-room",
                "request_command": 109,
                "response_command": 1109,
                "message": "Live camera UI is ready. Runtime /startavatar media adapter is not resolved yet.",
            })
'''
new='''        if path == "/api/camera/start":
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length) or b"{}")
            with lock:
                connected = bool(state.get("connected"))
            if not connected:
                return self.send_json(409, {"ok": False, "state": "offline", "stream_ready": False, "error": "Robot is not connected"})
            try:
                room = run(_camera_room_request(str(data.get("platform") or "alphamini-web"), int(data.get("version") or 1)), timeout=25)
                code = int(room.get("result_code") or 0)
                if code != 0:
                    return self.send_json(409, {"ok": False, "state": "camera-rejected", "stream_ready": False, "transport": "agora-room", **room, "error": room.get("error_msg") or f"Camera rejected with code {code}"})
                return self.send_json(200, {"ok": True, "state": "session-ready", "stream_ready": False, "transport": "agora-room", "request_command": 109, **room, "message": "Camera session credentials received from Alpha Mini; browser media receiver is the remaining step."})
            except Exception as e:
                return self.send_json(502, {"ok": False, "state": "camera-request-failed", "stream_ready": False, "transport": "agora-room", "error": str(e)})
'''
if old not in s: raise SystemExit('camera placeholder block not found')
s=s.replace(old,new)
p.write_text(s,encoding='utf-8')
