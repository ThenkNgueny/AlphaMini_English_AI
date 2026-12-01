from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SDK = ROOT / "sdk"
sys.path.insert(0, str(SDK))
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

from mini.channels import msg_utils
from mini.pb2.pccodemao_message_pb2 import Message
from mini.tool.pb2.PyPi_UploadScript_pb2 import UploadScript, UploadScriptResponse
import websockets


class Handler(BaseHTTPRequestHandler):
    box = {}
    event = threading.Event()

    def log_message(self, *_args):
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length)
        try:
            self.__class__.box["data"] = json.loads(raw.decode("utf-8", "replace"))
        except Exception:
            self.__class__.box["data"] = {"raw": raw.decode("utf-8", "replace")}
        self.__class__.event.set()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")


async def send(robot: str, cmd: int, filename: str, content: bytes | None = None, timeout: float = 20.0):
    request = UploadScript()
    request.fileName = filename
    request.createTime = int(time.time() * 1000)
    if content is not None:
        request.content = content
    serial = int(time.time() * 1000000) & 0x7FFFFFFF
    frame = msg_utils.build_request_msg(cmd, send_serial=serial, request=request)
    async with websockets.connect(f"ws://{robot}:8801", max_size=4 * 1024 * 1024) as ws:
        await ws.send(msg_utils.base64_encode(frame.SerializeToString()))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            raw = await asyncio.wait_for(ws.recv(), max(0.1, deadline - time.monotonic()))
            message = Message()
            message.ParseFromString(msg_utils.base64_decode(raw))
            if int(message.header.command) != int(cmd):
                continue
            response = UploadScriptResponse()
            response.ParseFromString(message.bodyData)
            return int(response.resultCode), str(response.message or "")
    raise TimeoutError(f"robot cmd {cmd} timed out")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--robot", required=True)
    ap.add_argument("--pc-ip", required=True)
    ap.add_argument("--timeout", type=float, default=30.0)
    ap.add_argument("--start", action="store_true")
    args = ap.parse_args()

    server = ThreadingHTTPServer(("0.0.0.0", 0), Handler)
    server.daemon_threads = True
    port = int(server.server_address[1])
    threading.Thread(target=server.serve_forever, daemon=True).start()

    callback = f"http://{args.pc_ip}:{port}/result"
    robot_script = f'''import json, subprocess, urllib.request, time

def sh(cmd):
    try:
        p=subprocess.Popen(cmd,shell=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        out=p.communicate()[0].decode("utf-8","replace")
        return {{"rc":p.returncode,"out":out}}
    except Exception as e:
        return {{"rc":-1,"out":str(e)}}

out={{}}
if {args.start!r}:
    out["start"]=sh("PATH=/system/bin:/system/xbin:/vendor/bin:$PATH /system/bin/am startservice --user 0 -n com.ubt.pccodemao/com.ubtrobot.pccodemao.PcCodemaoMasterService")
    time.sleep(5)
for key,cmd in [
    ("id","id"),
    ("packages","/system/bin/pm list packages | grep -i -E 'pccodemao|codemao|ubt' | head -80"),
    ("path","/system/bin/pm path com.ubt.pccodemao"),
    ("process","/system/bin/ps | grep -i -E 'pccodemao|codemao'"),
    ("package","/system/bin/dumpsys package com.ubt.pccodemao | head -320"),
    ("activity","/system/bin/dumpsys activity processes | grep -i -A6 -B4 pccodemao | head -160"),
    ("services","/system/bin/dumpsys activity services com.ubt.pccodemao | head -200"),
    ("resolve","/system/bin/cmd package resolve-activity --brief com.ubt.pccodemao 2>&1 || true")
]:
    out[key]=sh(cmd)
req=urllib.request.Request({callback!r},data=json.dumps(out).encode("utf-8"),headers={{"Content-Type":"application/json"}},method="POST")
urllib.request.urlopen(req,timeout=15).read()
'''
    async def run():
        print("UPLOAD", await send(args.robot, 8, "alphamini_probe_pccodemao.py", robot_script.encode("utf-8"), 20))
        print("RUN", await send(args.robot, 10, "alphamini_probe_pccodemao.py", None, 25))

    try:
        asyncio.run(run())
        if not Handler.event.wait(args.timeout):
            raise TimeoutError("no callback from robot")
        print(json.dumps(Handler.box.get("data"), ensure_ascii=False, indent=2))
    finally:
        server.shutdown()


if __name__ == "__main__":
    main()
