from __future__ import annotations
import argparse, asyncio, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION","python")
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"sdk"))
from mini.channels import msg_utils
from mini.pb2.pccodemao_message_pb2 import Message
from mini.tool.pb2.PyPi_UploadScript_pb2 import UploadScript,UploadScriptResponse
import websockets

class Handler(BaseHTTPRequestHandler):
    output: Path | None = None
    done = threading.Event()
    error = None
    def log_message(self,*a): return
    def do_POST(self):
        try:
            n=int(self.headers.get("Content-Length","0") or 0)
            if not self.__class__.output: raise RuntimeError("no output")
            with self.__class__.output.open("wb") as f:
                remaining=n
                while remaining:
                    chunk=self.rfile.read(min(1024*1024,remaining))
                    if not chunk: break
                    f.write(chunk); remaining-=len(chunk)
            if remaining: raise IOError(f"short body {remaining}")
            self.send_response(200);self.end_headers();self.wfile.write(b"ok")
        except Exception as exc:
            self.__class__.error=repr(exc)
            self.send_response(500);self.end_headers()
        finally:
            self.__class__.done.set()

async def send(robot,cmd,fn,content=None,timeout=30):
    q=UploadScript();q.fileName=fn;q.createTime=int(time.time()*1000)
    if content is not None:q.content=content
    fr=msg_utils.build_request_msg(cmd,send_serial=int(time.time()*1000000)&0x7fffffff,request=q)
    async with websockets.connect(f"ws://{robot}:8801",max_size=16*1024*1024) as ws:
        await ws.send(msg_utils.base64_encode(fr.SerializeToString()));end=time.time()+timeout
        while time.time()<end:
            raw=await asyncio.wait_for(ws.recv(),end-time.time());m=Message();m.ParseFromString(msg_utils.base64_decode(raw))
            if int(m.header.command)!=cmd:continue
            rr=UploadScriptResponse();rr.ParseFromString(m.bodyData)
            if int(rr.resultCode)!=0: raise RuntimeError((rr.resultCode,rr.message))
            return str(rr.message or "")
    raise TimeoutError()

def main():
    ap=argparse.ArgumentParser();ap.add_argument("--robot",required=True);ap.add_argument("--pc-ip",required=True);ap.add_argument("--remote",required=True);ap.add_argument("--output",required=True);args=ap.parse_args()
    output=Path(args.output);output.parent.mkdir(parents=True,exist_ok=True);Handler.output=output
    sv=ThreadingHTTPServer(("0.0.0.0",0),Handler);sv.daemon_threads=True;port=sv.server_address[1]
    threading.Thread(target=sv.serve_forever,daemon=True).start()
    callback=f"http://{args.pc_ip}:{port}/file"
    code=f"""import os,urllib.request
p={args.remote!r}
data=open(p,'rb').read()
req=urllib.request.Request({callback!r},data=data,headers={{'Content-Type':'application/octet-stream'}},method='POST')
urllib.request.urlopen(req,timeout=60).read()
print(len(data))
"""
    async def run():
        await send(args.robot,8,"alphamini_pull_file.py",code.encode(),20)
        await send(args.robot,10,"alphamini_pull_file.py",None,80)
    try:
        asyncio.run(run())
        if not Handler.done.wait(90): raise TimeoutError("no callback")
        if Handler.error: raise RuntimeError(Handler.error)
        print(f"SAVED {output} {output.stat().st_size} bytes")
    finally: sv.shutdown()
if __name__=="__main__": main()
