from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import socket
import struct
import sys
import threading
import time
from pathlib import Path

os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sdk"))

from mini.channels import msg_utils
from mini.pb2.pccodemao_message_pb2 import Message
from mini.tool.pb2.PyPi_UploadScript_pb2 import UploadScript, UploadScriptResponse
import websockets

DEX = ROOT / "tools" / "camera" / "video_bridge.dex"


def recv_exact(conn: socket.socket, n: int) -> bytes:
    out = bytearray()
    while len(out) < n:
        chunk = conn.recv(n - len(out))
        if not chunk:
            raise EOFError("socket closed")
        out.extend(chunk)
    return bytes(out)


async def send(robot: str, command: int, filename: str, content: bytes | None = None, timeout: float = 25):
    q = UploadScript()
    q.fileName = filename
    q.createTime = int(time.time() * 1000)
    if content is not None:
        q.content = content
    frame = msg_utils.build_request_msg(
        command,
        send_serial=int(time.time() * 1_000_000) & 0x7FFFFFFF,
        request=q,
    )
    async with websockets.connect(f"ws://{robot}:8801", max_size=8 * 1024 * 1024) as ws:
        await ws.send(msg_utils.base64_encode(frame.SerializeToString()))
        end = time.time() + timeout
        while time.time() < end:
            raw = await asyncio.wait_for(ws.recv(), end - time.time())
            msg = Message()
            msg.ParseFromString(msg_utils.base64_decode(raw))
            if int(msg.header.command) != command:
                continue
            rr = UploadScriptResponse()
            rr.ParseFromString(msg.bodyData)
            if int(rr.resultCode) != 0:
                raise RuntimeError((rr.resultCode, rr.message))
            return str(rr.message or "")
    raise TimeoutError(f"command {command} timed out")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--robot", required=True)
    ap.add_argument("--pc-ip", required=True)
    ap.add_argument("--port", type=int, default=8826)
    ap.add_argument("--frames", type=int, default=12)
    ap.add_argument("--camera-id", type=int, default=0)
    args = ap.parse_args()

    frames: list[dict] = []
    errors: list[str] = []
    ready = threading.Event()

    def listener():
        try:
            s = socket.socket()
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("0.0.0.0", args.port))
            s.listen(1)
            s.settimeout(30)
            ready.set()
            conn, addr = s.accept()
            conn.settimeout(8)
            magic = struct.unpack(">I", recv_exact(conn, 4))[0]
            if magic != 0x414D5650:
                raise RuntimeError(f"bad magic {magic:#x}")
            started = time.time()
            while len(frames) < args.frames and time.time() - started < 20:
                width, height, size = struct.unpack(">III", recv_exact(conn, 12))
                if not (1000 <= size <= 2_000_000):
                    raise RuntimeError(f"invalid frame size {size}")
                data = recv_exact(conn, size)
                frames.append({
                    "i": len(frames) + 1,
                    "w": width,
                    "h": height,
                    "bytes": size,
                    "jpeg": data[:2] == b"\xff\xd8" and data[-2:] == b"\xff\xd9",
                    "sha": hashlib.sha256(data).hexdigest()[:16],
                    "t": round(time.time() - started, 3),
                })
            conn.close()
            s.close()
        except Exception as exc:
            errors.append(repr(exc))
            ready.set()

    runner = f"""import subprocess,os,time
base='/storage/emulated/0/Android/data/com.ubt.pccodemao/files/pyscripts'
dex=base+'/alphamini_video_bridge.dex'
log='/sdcard/alphamini_video_bridge.log'
env=os.environ.copy()
env['PATH']='/system/bin:/system/xbin:/vendor/bin:/data/data/com.termux/files/usr/bin'
env['CLASSPATH']=dex
subprocess.call("pkill -f 'VideoBridge' >/dev/null 2>&1",shell=True)
time.sleep(0.5)
binary='/system/bin/app_process64' if os.path.exists('/system/bin/app_process64') else '/system/bin/app_process'
with open(log,'wb') as f:
    p=subprocess.Popen([binary,'/system/bin','VideoBridge','{args.pc_ip}','{args.port}','{args.camera_id}'],env=env,stdout=f,stderr=subprocess.STDOUT)
open('/sdcard/alphamini_video_bridge.pid','w').write(str(p.pid))
print(p.pid)
"""

    t = threading.Thread(target=listener, daemon=True)
    t.start()
    ready.wait(3)

    async def run():
        print("UPLOAD_DEX", await send(args.robot, 8, "alphamini_video_bridge.dex", DEX.read_bytes(), 25))
        print("UPLOAD_RUNNER", await send(args.robot, 8, "alphamini_start_video_bridge.py", runner.encode("utf-8"), 25))
        print("RUN", await send(args.robot, 10, "alphamini_start_video_bridge.py", None, 25))

    try:
        asyncio.run(run())
        t.join(28)
    finally:
        try:
            stop_script = b"import subprocess\nsubprocess.call(\"pkill -f 'VideoBridge' >/dev/null 2>&1\",shell=True)\n"
            asyncio.run(send(args.robot, 8, "alphamini_stop_video_bridge.py", stop_script, 10))
            asyncio.run(send(args.robot, 10, "alphamini_stop_video_bridge.py", None, 10))
        except Exception:
            pass

    print(json.dumps({"frames": frames, "errors": errors}, ensure_ascii=False, indent=2))
    return 0 if frames and all(x.get("jpeg") for x in frames) else 2


if __name__ == "__main__":
    raise SystemExit(main())
