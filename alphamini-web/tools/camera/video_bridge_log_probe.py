import os,sys,time,json,asyncio,threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION","python")
sys.path.insert(0,r"D:\KB\english-robot-rag\alphamini-web\sdk")
from mini.channels import msg_utils
from mini.pb2.pccodemao_message_pb2 import Message
from mini.tool.pb2.PyPi_UploadScript_pb2 import UploadScript,UploadScriptResponse
import websockets
ROBOT="192.168.52.251"; PORT=8827; box={}; ev=threading.Event()
class H(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def do_POST(self):
        n=int(self.headers.get("Content-Length","0")); box["d"]=json.loads(self.rfile.read(n).decode("utf-8","replace")); ev.set()
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
sv=ThreadingHTTPServer(("0.0.0.0",PORT),H); threading.Thread(target=sv.serve_forever,daemon=True).start()
async def send(c,fn,content=None,timeout=25):
    q=UploadScript(); q.fileName=fn; q.createTime=int(time.time()*1000)
    if content is not None:q.content=content
    fr=msg_utils.build_request_msg(c,send_serial=int(time.time()*1000000)&0x7fffffff,request=q)
    async with websockets.connect(f"ws://{ROBOT}:8801",max_size=4*1024*1024) as ws:
        await ws.send(msg_utils.base64_encode(fr.SerializeToString())); end=time.time()+timeout
        while time.time()<end:
            raw=await asyncio.wait_for(ws.recv(),end-time.time()); m=Message(); m.ParseFromString(msg_utils.base64_decode(raw))
            if int(m.header.command)!=c: continue
            rr=UploadScriptResponse();rr.ParseFromString(m.bodyData); return rr.resultCode,rr.message
script=r'''import os,subprocess,json,urllib.request
p='/sdcard/alphamini_video_raw_bridge.log'
out={'log':open(p,'rb').read().decode('utf-8','replace') if os.path.exists(p) else 'NO_LOG',
'pid':open('/sdcard/alphamini_video_raw_bridge.pid').read() if os.path.exists('/sdcard/alphamini_video_raw_bridge.pid') else '',
'ps':subprocess.check_output("ps | grep -E 'VideoBridge|app_process' || true",shell=True).decode('utf-8','replace')}
req=urllib.request.Request('http://192.168.52.13:8827/x',data=json.dumps(out).encode(),headers={'Content-Type':'application/json'},method='POST')
urllib.request.urlopen(req,timeout=15).read()
'''
async def main():
    print(await send(8,'alphamini_video_bridge_log.py',script.encode()))
    print(await send(10,'alphamini_video_bridge_log.py',None,25))
asyncio.run(main()); print("WAIT",ev.wait(30)); print(json.dumps(box.get("d"),indent=2)); sv.shutdown()
