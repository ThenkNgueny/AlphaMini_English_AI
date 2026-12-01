from __future__ import annotations
import argparse, asyncio, json, os, sys, threading, time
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
    total = 0
    received: set[int] = set()
    done = threading.Event()
    lock=threading.Lock()
    error=None
    def log_message(self,*a): return
    def do_POST(self):
        try:
            offset=int(self.headers.get("X-Offset","0"))
            total=int(self.headers.get("X-Total","0"))
            n=int(self.headers.get("Content-Length","0") or 0)
            data=self.rfile.read(n)
            if len(data)!=n: raise IOError(f"short chunk {offset} {len(data)}/{n}")
            with self.__class__.lock:
                self.__class__.total=total
                mode="r+b" if self.__class__.output.exists() else "wb"
                with self.__class__.output.open(mode) as f:
                    f.seek(offset); f.write(data)
                self.__class__.received.add(offset)
                current=self.__class__.output.stat().st_size
                if current>=total and sum(min(4*1024*1024,max(0,total-o)) for o in self.__class__.received)>=total:
                    self.__class__.done.set()
            self.send_response(200);self.end_headers();self.wfile.write(b"ok")
        except Exception as exc:
            self.__class__.error=repr(exc);self.__class__.done.set()
            self.send_response(500);self.end_headers()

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
    ap=argparse.ArgumentParser()
    ap.add_argument("--robot",required=True);ap.add_argument("--pc-ip",required=True)
    ap.add_argument("--remote",required=True);ap.add_argument("--output",required=True)
    ap.add_argument("--chunk-mb",type=int,default=4)
    args=ap.parse_args()
    output=Path(args.output);output.parent.mkdir(parents=True,exist_ok=True)
    if output.exists(): output.unlink()
    Handler.output=output
    sv=ThreadingHTTPServer(("0.0.0.0",0),Handler);sv.daemon_threads=True;port=sv.server_address[1]
    threading.Thread(target=sv.serve_forever,daemon=True).start()
    cb=f"http://{args.pc_ip}:{port}/chunk"; chunk=args.chunk_mb*1024*1024
    code=f"""import os,urllib.request,time
p={args.remote!r}; cb={cb!r}; chunk={chunk}
total=os.path.getsize(p)
with open(p,'rb') as f:
 offset=0
 while offset<total:
  data=f.read(chunk)
  req=urllib.request.Request(cb,data=data,headers={{'Content-Type':'application/octet-stream','X-Offset':str(offset),'X-Total':str(total)}},method='POST')
  urllib.request.urlopen(req,timeout=30).read()
  offset+=len(data)
print(total)
"""
    async def run():
        await send(args.robot,8,"alphamini_pull_chunks.py",code.encode(),20)
        await send(args.robot,10,"alphamini_pull_chunks.py",None,240)
    try:
        asyncio.run(run())
        if not Handler.done.wait(30): raise TimeoutError("chunks not complete")
        if Handler.error: raise RuntimeError(Handler.error)
        print(f"SAVED {output} {output.stat().st_size} bytes")
    finally:sv.shutdown()
if __name__=="__main__":main()
