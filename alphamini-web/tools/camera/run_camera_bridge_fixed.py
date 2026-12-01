import os,sys,time,json,asyncio,threading,base64
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION","python")
ROOT=Path(r"D:\KB\english-robot-rag\alphamini-web")
sys.path.insert(0,str(ROOT/"sdk"))
from mini.channels import msg_utils
from mini.pb2.pccodemao_message_pb2 import Message
from mini.tool.pb2.PyPi_UploadScript_pb2 import UploadScript,UploadScriptResponse
import websockets
ROBOT="192.168.52.251"; PC="192.168.52.13"; PORT=8831
DEX=Path(r"D:\KB\english-robot-rag\alphamini-research\runtime\camera_bridge_fixed.dex").read_bytes()
box={};ev=threading.Event()
class H(BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def do_POST(self):
  n=int(self.headers.get("Content-Length","0"));box["d"]=json.loads(self.rfile.read(n).decode("utf-8","replace"));ev.set();self.send_response(200);self.end_headers();self.wfile.write(b"ok")
sv=ThreadingHTTPServer(("0.0.0.0",PORT),H);threading.Thread(target=sv.serve_forever,daemon=True).start()
async def send(c,fn,content=None,timeout=30):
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
   return str(rr.message)
b64=base64.b64encode(DEX).decode()
runner=f'''import base64,subprocess,os,json,urllib.request,time
path="/data/data/com.termux/files/home/camera_bridge_fixed.dex"
open(path,"wb").write(base64.b64decode("{b64}"))
env=os.environ.copy();env["PATH"]="/system/bin:/system/xbin:/data/data/com.termux/files/usr/bin";env["CLASSPATH"]=path+":/system/priv-app/VideoLive/VideoLive.apk"
out={{}}
try:
 p=subprocess.run(["/system/bin/app_process","/system/bin","com.chatgpt.CameraBridge"],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=20)
 out["bridge"]={{"code":p.returncode,"out":p.stdout.decode("utf-8","replace")}}
except Exception as e:out["bridge"]={{"exc":repr(e)}}
time.sleep(10)
try:
 p=subprocess.run("logcat -d -t 700 | grep -Ei 'startavatar|VideoManagerImpl|createRoom|onCameraPreview|videolive|ilive' | tail -220",shell=True,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=15)
 out["log"]=p.stdout.decode("utf-8","replace")
except Exception as e:out["log"]="ERR:"+repr(e)
req=urllib.request.Request("http://{PC}:{PORT}/x",data=json.dumps(out).encode(),headers={{"Content-Type":"application/json"}},method="POST");urllib.request.urlopen(req,timeout=15).read()
'''
async def main():
 print("UPLOAD",await send(8,"alphamini_run_camera_bridge_fixed.py",runner.encode(),25))
 print("RUN",await send(10,"alphamini_run_camera_bridge_fixed.py",None,35))
asyncio.run(main());print("WAIT",ev.wait(55));print(json.dumps(box.get("d"),ensure_ascii=False,indent=2));sv.shutdown()
