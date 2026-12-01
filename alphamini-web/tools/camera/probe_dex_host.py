from __future__ import annotations
import argparse,asyncio,json,sys,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/"sdk"))
from mini.channels import msg_utils
from mini.pb2.pccodemao_message_pb2 import Message
from mini.tool.pb2.PyPi_UploadScript_pb2 import UploadScript,UploadScriptResponse
import websockets

class BoxHandler(BaseHTTPRequestHandler):
    result=None; event=threading.Event()
    def log_message(self,*a):pass
    def do_POST(self):
        n=int(self.headers.get("Content-Length","0") or 0);raw=self.rfile.read(n)
        try:self.__class__.result=json.loads(raw.decode("utf-8","replace"))
        except Exception:self.__class__.result={"raw":raw.decode("utf-8","replace")}
        self.__class__.event.set();self.send_response(200);self.end_headers();self.wfile.write(b"ok")

async def send(robot,c,fn,content=None,timeout=25):
    q=UploadScript();q.fileName=fn;q.createTime=int(time.time()*1000)
    if content is not None:q.content=content
    fr=msg_utils.build_request_msg(c,send_serial=int(time.time()*1000000)&0x7fffffff,request=q)
    async with websockets.connect(f"ws://{robot}:8801",max_size=8*1024*1024) as ws:
        await ws.send(msg_utils.base64_encode(fr.SerializeToString()));end=time.time()+timeout
        while time.time()<end:
            raw=await asyncio.wait_for(ws.recv(),end-time.time());m=Message();m.ParseFromString(msg_utils.base64_decode(raw))
            if int(m.header.command)!=c:continue
            rr=UploadScriptResponse();rr.ParseFromString(m.bodyData)
            if int(rr.resultCode)!=0:raise RuntimeError((rr.resultCode,rr.message))
            return rr.message
    raise TimeoutError()

def main():
    ap=argparse.ArgumentParser();ap.add_argument("--robot",required=True);ap.add_argument("--pc-ip",required=True)
    ap.add_argument("--dex",required=True);ap.add_argument("--class-name",required=True);ap.add_argument("--port",type=int,default=8825);ap.add_argument("--timeout",type=int,default=25)
    a=ap.parse_args();dex_path=Path(a.dex);dex_name=dex_path.name;runner_name=dex_path.stem+"_runner.py"
    runner=f'''import subprocess,os,json,urllib.request
base="/storage/emulated/0/Android/data/com.ubt.pccodemao/files/pyscripts"
dex=base+"/{dex_name}"
env=os.environ.copy();env["PATH"]="/system/bin:/system/xbin:/vendor/bin:"+env.get("PATH","");env["CLASSPATH"]=dex
binary="/system/bin/app_process64" if os.path.exists("/system/bin/app_process64") else "/system/bin/app_process"
cmd=[binary,"/system/bin",{a.class_name!r}]
try:
 p=subprocess.Popen(cmd,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
 try:
  data=p.communicate(timeout={a.timeout})[0];out={{"exit_code":p.returncode,"output":data.decode("utf-8","replace")}}
 except subprocess.TimeoutExpired:
  p.kill();data=p.communicate()[0];out={{"timeout":True,"exit_code":p.returncode,"output":data.decode("utf-8","replace")}}
except Exception as e:out={{"error":repr(e)}}
try:
 q=subprocess.run("/system/bin/logcat -d -t 500 | grep -Ei 'camera|CameraService|CameraManager' | tail -220",shell=True,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=8)
 out["logcat"]=q.stdout.decode("utf-8","replace")
except Exception as e:out["logcat_error"]=repr(e)
req=urllib.request.Request("http://{a.pc_ip}:{a.port}/x",data=json.dumps(out).encode(),headers={{"Content-Type":"application/json"}},method="POST");urllib.request.urlopen(req,timeout=15).read()
'''
    async def run():
        print("DEX",await send(a.robot,8,dex_name,dex_path.read_bytes()))
        print("RUNNER",await send(a.robot,8,runner_name,runner.encode()))
        print("RUN",await send(a.robot,10,runner_name,None,a.timeout+12))
    sv=ThreadingHTTPServer(("0.0.0.0",a.port),BoxHandler);threading.Thread(target=sv.serve_forever,daemon=True).start()
    try:
        asyncio.run(run());print("CALLBACK",BoxHandler.event.wait(a.timeout+25));print(json.dumps(BoxHandler.result,ensure_ascii=False,indent=2))
    finally:sv.shutdown()
if __name__=="__main__":main()
