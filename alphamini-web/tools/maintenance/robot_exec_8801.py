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

class H(BaseHTTPRequestHandler):
    data=b""; ev=threading.Event()
    def log_message(self,*a): return
    def do_POST(self):
        n=int(self.headers.get("Content-Length","0") or 0)
        self.__class__.data=self.rfile.read(n);self.__class__.ev.set()
        self.send_response(200);self.end_headers();self.wfile.write(b"ok")

async def send(robot,cmd,fn,content=None,timeout=20):
    q=UploadScript();q.fileName=fn;q.createTime=int(time.time()*1000)
    if content is not None:q.content=content
    fr=msg_utils.build_request_msg(cmd,send_serial=int(time.time()*1000000)&0x7fffffff,request=q)
    async with websockets.connect(f"ws://{robot}:8801",max_size=8*1024*1024) as ws:
        await ws.send(msg_utils.base64_encode(fr.SerializeToString()));end=time.time()+timeout
        while time.time()<end:
            raw=await asyncio.wait_for(ws.recv(),end-time.time());m=Message();m.ParseFromString(msg_utils.base64_decode(raw))
            if int(m.header.command)!=cmd:continue
            rr=UploadScriptResponse();rr.ParseFromString(m.bodyData)
            if int(rr.resultCode)!=0: raise RuntimeError((rr.resultCode,rr.message))
            return str(rr.message or "")
    raise TimeoutError()

def main():
    ap=argparse.ArgumentParser();ap.add_argument("--robot",required=True);ap.add_argument("--pc-ip",required=True);ap.add_argument("--command",required=True);ap.add_argument("--timeout",type=float,default=20);args=ap.parse_args()
    sv=ThreadingHTTPServer(("0.0.0.0",0),H);sv.daemon_threads=True;port=sv.server_address[1]
    threading.Thread(target=sv.serve_forever,daemon=True).start()
    cb=f"http://{args.pc_ip}:{port}/x"
    code=f"""import subprocess,urllib.request,os
env=os.environ.copy();env['PATH']='/system/bin:/system/xbin:/vendor/bin:/data/data/com.termux/files/usr/bin:'+env.get('PATH','')
try:
 p=subprocess.run({args.command!r},shell=True,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout={args.timeout!r})
 data=p.stdout
except Exception as e:
 data=('ERR:'+repr(e)).encode()
urllib.request.urlopen(urllib.request.Request({cb!r},data=data if data else b'EMPTY',method='POST'),timeout=15).read()
"""
    async def run():
        await send(args.robot,8,"alphamini_exec_probe.py",code.encode(),15)
        await send(args.robot,10,"alphamini_exec_probe.py",None,max(20,args.timeout+8))
    try:
        asyncio.run(run())
        if not H.ev.wait(args.timeout+20): raise TimeoutError("no callback")
        sys.stdout.buffer.write(H.data)
    finally:sv.shutdown()
if __name__=="__main__":main()
