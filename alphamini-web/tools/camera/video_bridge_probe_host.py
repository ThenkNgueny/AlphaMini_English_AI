import os, sys, time, json, asyncio, threading, socket, struct, hashlib
from pathlib import Path

os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")
ROOT = Path(r"D:\KB\english-robot-rag\alphamini-web")
sys.path.insert(0, str(ROOT / "sdk"))

from mini.channels import msg_utils
from mini.pb2.pccodemao_message_pb2 import Message
from mini.tool.pb2.PyPi_UploadScript_pb2 import UploadScript, UploadScriptResponse
import websockets

ROBOT = "192.168.52.251"
PC = "192.168.52.13"
PORT = 8826
DEX = ROOT / "tools" / "camera" / "video_bridge.dex"
frames = []
errors = []
ready = threading.Event()

def recv_exact(conn, n):
    out = bytearray()
    while len(out) < n:
        chunk = conn.recv(n - len(out))
        if not chunk:
            raise EOFError("socket closed")
        out.extend(chunk)
    return bytes(out)

def listener():
    try:
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("0.0.0.0", PORT))
        s.listen(1)
        s.settimeout(40)
        ready.set()
        conn, addr = s.accept()
        conn.settimeout(10)
        magic = struct.unpack(">I", recv_exact(conn, 4))[0]
        if magic != 0x414D5650:
            raise RuntimeError(f"bad magic {magic:#x}")
        started = time.time()
        while len(frames) < 12 and time.time() - started < 20:
            width, height, size = struct.unpack(">III", recv_exact(conn, 12))
            if not (1000 <= size <= 2_000_000):
                raise RuntimeError(f"invalid frame size {size}")
            data = recv_exact(conn, size)
            frames.append({
                "i": len(frames) + 1,
                "w": width, "h": height, "bytes": size,
                "jpeg": data[:2] == b"\xff\xd8" and data[-2:] == b"\xff\xd9",
                "sha": hashlib.sha256(data).hexdigest()[:16],
                "t": round(time.time() - started, 3),
            })
        conn.close()
        s.close()
    except Exception as e:
        errors.append(repr(e))
        ready.set()

async def send(command, filename, content=None, timeout=25):
    q = UploadScript()
    q.fileName = filename
    q.createTime = int(time.time() * 1000)
    if content is not None:
        q.content = content
    frame = msg_utils.build_request_msg(command, send_serial=int(time.time()*1000000) & 0x7fffffff, request=q)
    async with websockets.connect(f"ws://{ROBOT}:8801", max_size=8*1024*1024) as ws:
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
            return str(rr.message)

runner = f"""import subprocess,os,time
base='/storage/emulated/0/Android/data/com.ubt.pccodemao/files/pyscripts'
dex=base+'/alphamini_video_bridge.dex'
log='/sdcard/alphamini_video_bridge.log'
env=os.environ.copy()
env['PATH']='/system/bin:/system/xbin:/vendor/bin:/data/data/com.termux/files/usr/bin'
env['CLASSPATH']=dex
subprocess.call("pkill -f 'VideoBridge' >/dev/null 2>&1", shell=True)
time.sleep(0.5)
with open(log,'wb') as f:
    p=subprocess.Popen(['/system/bin/app_process64','/system/bin','VideoBridge','{PC}','{PORT}','0'], env=env, stdout=f, stderr=subprocess.STDOUT)
open('/sdcard/alphamini_video_bridge.pid','w').write(str(p.pid))
print(p.pid)
"""

async def main():
    print("UPLOAD_DEX", await send(8, "alphamini_video_bridge.dex", DEX.read_bytes(), 25))
    print("UPLOAD_RUNNER", await send(8, "alphamini_start_video_bridge.py", runner.encode(), 25))
    print("RUN", await send(10, "alphamini_start_video_bridge.py", None, 25))

t = threading.Thread(target=listener, daemon=True)
t.start()
ready.wait(3)
asyncio.run(main())
t.join(30)
print(json.dumps({"frames": frames, "errors": errors}, indent=2))
