from __future__ import annotations
import asyncio, os, sys, time
from pathlib import Path
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION","python")
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"sdk"))
from mini.channels import msg_utils
from mini.pb2.pccodemao_message_pb2 import Message
from mini.tool.pb2.PyPi_UploadScript_pb2 import UploadScript,UploadScriptResponse
import websockets

ROBOT=sys.argv[1] if len(sys.argv)>1 else "192.168.52.225"
DEX=Path(__file__).with_name("sound_direction_probe.dex")

async def send(cmd,fn,content=None,timeout=90):
    q=UploadScript();q.fileName=fn;q.createTime=int(time.time()*1000)
    if content is not None:q.content=content
    frame=msg_utils.build_request_msg(cmd,send_serial=int(time.time()*1_000_000)&0x7fffffff,request=q)
    async with websockets.connect(f"ws://{ROBOT}:8801",max_size=8*1024*1024) as ws:
        await ws.send(msg_utils.base64_encode(frame.SerializeToString()));end=time.time()+timeout
        while time.time()<end:
            raw=await asyncio.wait_for(ws.recv(),end-time.time());m=Message();m.ParseFromString(msg_utils.base64_decode(raw))
            if int(m.header.command)!=cmd:continue
            rr=UploadScriptResponse();rr.ParseFromString(m.bodyData);return int(rr.resultCode),str(rr.message or "")
    raise TimeoutError()

async def main():
    runner=r'''import os,subprocess
base="/storage/emulated/0/Android/data/com.ubt.pccodemao/files/pyscripts"
dex=base+"/sound_direction_probe.dex"
common="/system/priv-app/VideoLive/VideoLive.apk"
binary="/system/bin/app_process64" if os.path.exists("/system/bin/app_process64") else "/system/bin/app_process"
out=subprocess.check_output(["pm","list","packages","-f"],stderr=subprocess.STDOUT).decode("utf-8","ignore")
items=[]
for line in out.splitlines():
    line=line.strip()
    if not line.startswith("package:"):continue
    body=line[len("package:"):]
    if "=" not in body:continue
    path,pkg=body.rsplit("=",1)
    if path.endswith(".apk") and os.path.exists(path):items.append((path,pkg))
priority=[]
rest=[]
for item in items:
    s=(item[0]+" "+item[1]).lower()
    (priority if any(k in s for k in ("speech","voice","ubt","mini","code","video")) else rest).append(item)
result=[]
for path,pkg in priority+rest:
    env=os.environ.copy();env["CLASSPATH"]=dex+":"+common+":"+path
    try:
        p=subprocess.run([binary,"/system/bin","ClassProbeMain"],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=5)
        txt=p.stdout.decode("utf-8","ignore")
        if "WEINA_PRESENT" in txt:
            result.append(pkg+"="+path)
            break
    except Exception:
        pass
open("/sdcard/weina_owner.log","w").write("\n".join(result) if result else "NOT_FOUND")
'''
    print(await send(8,"sound_direction_probe.dex",DEX.read_bytes(),25))
    print(await send(8,"find_weina_owner_runner.py",runner.encode(),25))
    print(await send(10,"find_weina_owner_runner.py",None,90))

if __name__=="__main__": asyncio.run(main())
