from __future__ import annotations
import asyncio,json,sys,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/"sdk"))
from mini.channels import msg_utils
from mini.pb2.pccodemao_message_pb2 import Message
from mini.tool.pb2.PyPi_UploadScript_pb2 import UploadScript,UploadScriptResponse
import websockets
ROBOT="192.168.52.174"; PC="192.168.52.13"; PORT=8824
DEX=ROOT/"tools"/"camera"/"runtime"/"camera2_open_probe.dex"
box={};ev=threading.Event()
class H(BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def do_POST(self):
  n=int(self.headers.get("Content-Length","0"));raw=self.rfile.read(n);box["d"]=json.loads(raw.decode("utf-8","replace"));ev.set();self.send_response(200);self.end_headers();self.wfile.write(b"ok")
async def send(c,fn,content=None,timeout=25):
 q=UploadScript();q.fileName=fn;q.createTime=int(time.time()*1000)
 if content is not None:q.content=content
 fr=msg_utils.build_request_msg(c,send_serial=int(time.time()*1000000)&0x7fffffff,request=q)
 async with websockets.connect(f"ws://{ROBOT}:8801",max_size=8*1024*1024) as ws:
  await ws.send(msg_utils.base64_encode(fr.SerializeToString()));end=time.time()+timeout
  while time.time()<end:
   raw=await asyncio.wait_for(ws.recv(),end-time.time());m=Message();m.ParseFromString(msg_utils.base64_decode(raw))
   if int(m.header.command)!=c:continue
   rr=UploadScriptResponse();rr.ParseFromString(m.bodyData)
   if int(rr.resultCode)!=0:raise RuntimeError((rr.resultCode,rr.message))
   return rr.message
runner=f'''import subprocess,os,json,urllib.request
base="/storage/emulated/0/Android/data/com.ubt.pccodemao/files/pyscripts"
dex=base+"/camera2_open_probe.dex"
env=os.environ.copy();env["PATH"]="/system/bin:/system/xbin:/vendor/bin:"+env.get("PATH","");env["CLASSPATH"]=dex
binary="/system/bin/app_process64" if os.path.exists("/system/bin/app_process64") else "/system/bin/app_process"
cmd=[binary,"/system/bin","com.alphamini.Camera2OpenProbe"]
try:
 p=subprocess.run(cmd,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=20)
 out={{"exit_code":p.returncode,"output":p.stdout.decode("utf-8","replace")}}
except Exception as e: out={{"error":repr(e)}}
try:
 q=subprocess.run("/system/bin/logcat -d -t 320 | grep -Ei 'camera|Camera2OpenProbe' | tail -160",shell=True,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=8)
 out["logcat"]=q.stdout.decode("utf-8","replace")
except Exception as e: out["logcat_error"]=repr(e)
data=json.dumps(out).encode();req=urllib.request.Request("http://{PC}:{PORT}/x",data=data,headers={{"Content-Type":"application/json"}},method="POST");urllib.request.urlopen(req,timeout=15).read()
'''
async def main():
 print("DEX",await send(8,"camera2_open_probe.dex",DEX.read_bytes()))
 print("RUNNER",await send(8,"camera2_open_probe_runner.py",runner.encode()))
 print("RUN",await send(10,"camera2_open_probe_runner.py",None,30))
if __name__=="__main__":
 sv=ThreadingHTTPServer(("0.0.0.0",PORT),H);threading.Thread(target=sv.serve_forever,daemon=True).start()
 try:
  asyncio.run(main());print("CALLBACK",ev.wait(40));print(json.dumps(box.get("d"),ensure_ascii=False,indent=2))
 finally:sv.shutdown()
