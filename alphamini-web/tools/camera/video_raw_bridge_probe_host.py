import os, sys, time, json, asyncio, threading, socket, struct, hashlib
from pathlib import Path
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")
ROOT = Path(r"D:\KB\english-robot-rag\alphamini-web")
sys.path.insert(0, str(ROOT / "sdk"))
from mini.channels import msg_utils
from mini.pb2.pccodemao_message_pb2 import Message
from mini.tool.pb2.PyPi_UploadScript_pb2 import UploadScript, UploadScriptResponse
import websockets
ROBOT="192.168.52.251"; PC="192.168.52.13"; PORT=8829
DEX=ROOT/"tools"/"camera"/"video_raw_bridge.dex"
frames=[]; errors=[]; ready=threading.Event()
def recv_exact(c,n):
    b=bytearray()
    while len(b)<n:
        x=c.recv(n-len(b))
        if not x: raise EOFError("socket closed")
        b.extend(x)
    return bytes(b)
def listener():
    try:
        s=socket.socket();s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);s.bind(("0.0.0.0",PORT));s.listen(1);s.settimeout(40);ready.set()
        c,a=s.accept();c.settimeout(10)
        magic=struct.unpack(">I",recv_exact(c,4))[0]
        if magic!=0x414D5652: raise RuntimeError(f"bad magic {magic:#x}")
        started=time.time()
        while len(frames)<15 and time.time()-started<20:
            w,h,n=struct.unpack(">III",recv_exact(c,12))
            if n<1000 or n>4_000_000: raise RuntimeError(f"bad len {n}")
            d=recv_exact(c,n)
            frames.append({"i":len(frames)+1,"w":w,"h":h,"bytes":n,"sha":hashlib.sha256(d).hexdigest()[:12],"t":round(time.time()-started,3)})
        c.close();s.close()
    except Exception as e: errors.append(repr(e));ready.set()
async def send(cmd,fn,content=None,timeout=25):
    q=UploadScript();q.fileName=fn;q.createTime=int(time.time()*1000)
    if content is not None:q.content=content
    fr=msg_utils.build_request_msg(cmd,send_serial=int(time.time()*1000000)&0x7fffffff,request=q)
    async with websockets.connect(f"ws://{ROBOT}:8801",max_size=8*1024*1024) as ws:
        await ws.send(msg_utils.base64_encode(fr.SerializeToString()));end=time.time()+timeout
        while time.time()<end:
            raw=await asyncio.wait_for(ws.recv(),end-time.time());m=Message();m.ParseFromString(msg_utils.base64_decode(raw))
            if int(m.header.command)!=cmd: continue
            rr=UploadScriptResponse();rr.ParseFromString(m.bodyData)
            if int(rr.resultCode)!=0: raise RuntimeError((rr.resultCode,rr.message))
            return str(rr.message)
runner=f"""import subprocess,os,time
base='/storage/emulated/0/Android/data/com.ubt.pccodemao/files/pyscripts'
dex=base+'/alphamini_video_raw_bridge.dex'
log='/sdcard/alphamini_video_raw_bridge.log'
env=os.environ.copy();env['PATH']='/system/bin:/system/xbin:/vendor/bin:/data/data/com.termux/files/usr/bin';env['CLASSPATH']=dex
subprocess.call("pkill -f 'VideoRawBridge' >/dev/null 2>&1",shell=True);time.sleep(0.4)
with open(log,'wb') as f:
 p=subprocess.Popen(['/system/bin/app_process64','/system/bin','VideoRawBridge','{PC}','{PORT}'],env=env,stdout=f,stderr=subprocess.STDOUT)
open('/sdcard/alphamini_video_raw_bridge.pid','w').write(str(p.pid))
print(p.pid)
"""
async def main():
    print("UPLOAD_DEX",await send(8,"alphamini_video_raw_bridge.dex",DEX.read_bytes(),25))
    print("UPLOAD_RUNNER",await send(8,"alphamini_start_video_raw_bridge.py",runner.encode(),25))
    print("RUN",await send(10,"alphamini_start_video_raw_bridge.py",None,25))
t=threading.Thread(target=listener,daemon=True);t.start();ready.wait(3)
asyncio.run(main());t.join(30)
print(json.dumps({"frames":frames,"errors":errors},indent=2))
