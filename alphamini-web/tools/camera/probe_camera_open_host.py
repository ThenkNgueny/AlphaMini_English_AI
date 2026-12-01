from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sdk"))

from mini.channels import msg_utils
from mini.pb2.pccodemao_message_pb2 import Message
from mini.tool.pb2.PyPi_UploadScript_pb2 import UploadScript, UploadScriptResponse
import websockets

ROBOT = "192.168.52.174"
CALLBACK_IP = "192.168.52.13"
CALLBACK_PORT = 8823
DEX_PATH = ROOT / "tools" / "camera" / "runtime" / "camera_open_probe.dex"

box: dict[str, object] = {}
done = threading.Event()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        try:
            box["result"] = json.loads(raw.decode("utf-8", "replace"))
        except Exception as exc:
            box["result"] = {"decode_error": repr(exc), "raw": raw.decode("utf-8", "replace")}
        done.set()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")


async def send(command: int, filename: str, content: bytes | None = None, timeout: float = 30.0):
    req = UploadScript()
    req.fileName = filename
    req.createTime = int(time.time() * 1000)
    if content is not None:
        req.content = content
    frame = msg_utils.build_request_msg(
        command,
        send_serial=int(time.time() * 1_000_000) & 0x7FFFFFFF,
        request=req,
    )
    async with websockets.connect(f"ws://{ROBOT}:8801", max_size=8 * 1024 * 1024) as ws:
        await ws.send(msg_utils.base64_encode(frame.SerializeToString()))
        deadline = time.time() + timeout
        while time.time() < deadline:
            raw = await asyncio.wait_for(ws.recv(), deadline - time.time())
            msg = Message()
            msg.ParseFromString(msg_utils.base64_decode(raw))
            if int(msg.header.command) != command:
                continue
            resp = UploadScriptResponse()
            resp.ParseFromString(msg.bodyData)
            if int(resp.resultCode) != 0:
                raise RuntimeError(f"command {command} failed: {resp.resultCode} {resp.message}")
            return str(resp.message)
    raise TimeoutError(f"command {command} timed out")


RUNNER = r'''import json, os, subprocess, urllib.request
base="/storage/emulated/0/Android/data/com.ubt.pccodemao/files/pyscripts"
dex=base+"/camera_open_probe.dex"
env=os.environ.copy()
env["PATH"]="/system/bin:/system/xbin:/vendor/bin:"+env.get("PATH","")
env["CLASSPATH"]=dex
cmd=["/system/bin/app_process64","/system/bin","com.alphamini.CameraOpenProbe"]
if not os.path.exists(cmd[0]):
    cmd[0]="/system/bin/app_process"
def shell(command):
    try:
        p=subprocess.run(command,shell=True,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=15)
        return {"code":p.returncode,"out":p.stdout.decode("utf-8","replace")}
    except Exception as exc:
        return {"error":repr(exc)}
out={"dex_exists":os.path.exists(dex),"dex_bytes":os.path.getsize(dex) if os.path.exists(dex) else -1,"cmd":cmd}
out["id"]=shell("/system/bin/id")
out["packages_uid"]=shell("/system/bin/pm list packages -U --user 0 | grep -E '10025|u0_a25'")
out["processes_uid"]=shell("/system/bin/ps -A | grep -E 'u0_a25|10025'")
out["proc_parent"]=shell("/system/bin/cat /proc/$PPID/cmdline 2>/dev/null; echo; /system/bin/cat /proc/$PPID/status 2>/dev/null | head -25")
out["run_as_videolive"]=shell("/system/bin/run-as com.ubt.mini.videolive /system/bin/id")
out["run_as_pccodemao"]=shell("/system/bin/run-as com.ubt.pccodemao /system/bin/id")
out["camera_services"]=shell("/system/bin/service list | grep -i camera")
out["camera_dump"]=shell("/system/bin/dumpsys media.camera | head -160")
out["uid_packages"]=shell("/system/bin/dumpsys package packages | grep -B 6 -A 24 'userId=10025' | head -240")
out["appops_uid"]=shell("/system/bin/appops get --uid 10025 CAMERA")
out["package_permissions"]=shell("/system/bin/dumpsys package com.ubt.pccodemao | grep -i -E 'CAMERA|userId|granted=true' | head -120")
try:
    shell("/system/bin/logcat -c")
    p=subprocess.run(cmd,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=20)
    out["exit_code"]=p.returncode
    out["output"]=p.stdout.decode("utf-8","replace")
    out["logcat"]=shell("/system/bin/logcat -d -t 520 | tail -420")
except Exception as exc:
    out["error"]=repr(exc)
data=json.dumps(out).encode("utf-8")
req=urllib.request.Request("http://192.168.52.13:8823/result",data=data,headers={"Content-Type":"application/json"},method="POST")
urllib.request.urlopen(req,timeout=15).read()
'''


async def main():
    print("UPLOAD_DEX", await send(8, "camera_open_probe.dex", DEX_PATH.read_bytes(), 25))
    print("UPLOAD_RUNNER", await send(8, "camera_open_probe_runner.py", RUNNER.encode("utf-8"), 25))
    print("RUNNER", await send(10, "camera_open_probe_runner.py", None, 35))


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", CALLBACK_PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        asyncio.run(main())
        print("CALLBACK", done.wait(40))
        print(json.dumps(box.get("result"), ensure_ascii=False, indent=2))
    finally:
        server.shutdown()
