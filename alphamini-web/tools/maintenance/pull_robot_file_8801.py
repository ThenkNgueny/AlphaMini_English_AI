from __future__ import annotations

import argparse, asyncio, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sdk"))

from mini.channels import msg_utils
from mini.pb2.pccodemao_message_pb2 import Message
from mini.tool.pb2.PyPi_UploadScript_pb2 import UploadScript, UploadScriptResponse
import websockets

class Sink(BaseHTTPRequestHandler):
    dest: Path | None = None
    done = threading.Event()
    error: str = ""
    size = 0
    def log_message(self, *_): return
    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length","0") or 0)
            if n <= 0:
                raise RuntimeError("empty upload")
            assert self.__class__.dest is not None
            self.__class__.dest.parent.mkdir(parents=True, exist_ok=True)
            remain=n
            with self.__class__.dest.open("wb") as f:
                while remain:
                    b=self.rfile.read(min(1024*1024, remain))
                    if not b: raise EOFError("upload truncated")
                    f.write(b); remain-=len(b)
            self.__class__.size=n
            self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
        except Exception as e:
            self.__class__.error=repr(e)
            self.send_response(500); self.end_headers()
        finally:
            self.__class__.done.set()

async def send(robot, cmd, fn, content=None, timeout=25):
    q=UploadScript();q.fileName=fn;q.createTime=int(time.time()*1000)
    if content is not None:q.content=content
    fr=msg_utils.build_request_msg(cmd,send_serial=int(time.time()*1000000)&0x7fffffff,request=q)
    async with websockets.connect(f"ws://{robot}:8801",max_size=8*1024*1024) as ws:
        await ws.send(msg_utils.base64_encode(fr.SerializeToString()))
        end=time.time()+timeout
        while time.time()<end:
            raw=await asyncio.wait_for(ws.recv(),end-time.time())
            m=Message();m.ParseFromString(msg_utils.base64_decode(raw))
            if int(m.header.command)!=cmd: continue
            rr=UploadScriptResponse();rr.ParseFromString(m.bodyData)
            if int(rr.resultCode)!=0: raise RuntimeError((rr.resultCode,rr.message))
            return str(rr.message or "")
    raise TimeoutError(f"command {cmd} timed out")

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--robot",required=True)
    ap.add_argument("--pc-ip",required=True)
    ap.add_argument("--remote",required=True)
    ap.add_argument("--out",required=True)
    ap.add_argument("--timeout",type=float,default=90)
    args=ap.parse_args()

    Sink.dest=Path(args.out)
    server=ThreadingHTTPServer(("0.0.0.0",0),Sink)
    server.daemon_threads=True
    port=server.server_address[1]
    threading.Thread(target=server.serve_forever,daemon=True).start()
    url=f"http://{args.pc_ip}:{port}/upload"
    code=f"""import os,urllib.request
p={args.remote!r}
u={url!r}
with open(p,'rb') as f:
    data=f.read()
req=urllib.request.Request(u,data=data,headers={{'Content-Type':'application/octet-stream'}},method='POST')
urllib.request.urlopen(req,timeout=60).read()
"""
    async def run():
        await send(args.robot,8,"alphamini_pull_file.py",code.encode(),20)
        await send(args.robot,10,"alphamini_pull_file.py",None,30)
    try:
        asyncio.run(run())
        if not Sink.done.wait(args.timeout):
            raise TimeoutError("robot file callback timeout")
        if Sink.error: raise RuntimeError(Sink.error)
        print(f"SAVED {Sink.dest} {Sink.size} bytes")
    finally:
        server.shutdown()

if __name__=="__main__": main()
