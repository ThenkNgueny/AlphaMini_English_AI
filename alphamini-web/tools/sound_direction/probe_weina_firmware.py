from __future__ import annotations
import asyncio, os, sys, time
from pathlib import Path
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sdk"))
from mini.channels import msg_utils
from mini.pb2.pccodemao_message_pb2 import Message
from mini.tool.pb2.PyPi_UploadScript_pb2 import UploadScript, UploadScriptResponse
import websockets

ROBOT = sys.argv[1] if len(sys.argv) > 1 else "192.168.52.225"
DEX = Path(__file__).with_name("sound_direction_probe.dex")

async def send(cmd, filename, content=None, timeout=30):
    q=UploadScript(); q.fileName=filename; q.createTime=int(time.time()*1000)
    if content is not None: q.content=content
    frame=msg_utils.build_request_msg(cmd, send_serial=int(time.time()*1000000)&0x7fffffff, request=q)
    async with websockets.connect(f"ws://{ROBOT}:8801", max_size=8*1024*1024) as ws:
        await ws.send(msg_utils.base64_encode(frame.SerializeToString()))
        end=time.time()+timeout
        while time.time()<end:
            raw=await asyncio.wait_for(ws.recv(), end-time.time())
            m=Message(); m.ParseFromString(msg_utils.base64_decode(raw))
            if int(m.header.command)!=cmd: continue
            rr=UploadScriptResponse(); rr.ParseFromString(m.bodyData)
            return int(rr.resultCode), str(rr.message or "")
    raise TimeoutError()

async def main():
    runner=r'''import glob,os,subprocess
base="/storage/emulated/0/Android/data/com.ubt.pccodemao/files/pyscripts"
dex=base+"/sound_direction_probe.dex"
paths=[dex]
try:
    out=subprocess.check_output(["pm","list","packages","-f"],stderr=subprocess.STDOUT).decode("utf-8","ignore")
    for line in out.splitlines():
        line=line.strip()
        if not line.startswith("package:"): continue
        body=line[len("package:"):]
        p=body.rsplit("=",1)[0] if "=" in body else body
        if p.endswith(".apk") and os.path.exists(p): paths.append(p)
except Exception:
    pass
for pat in ["/system/framework/*.jar","/system/priv-app/*/*.apk","/system/app/*/*.apk","/vendor/app/*/*.apk"]:
    paths.extend(glob.glob(pat))
seen=[]
for p in paths:
    if p not in seen: seen.append(p)
env=os.environ.copy()
env["PATH"]="/system/bin:/system/xbin:/vendor/bin:"+env.get("PATH","")
env["CLASSPATH"]=":".join(seen)
binary="/system/bin/app_process64" if os.path.exists("/system/bin/app_process64") else "/system/bin/app_process"
with open("/sdcard/weina_probe.log","wb") as f:
    subprocess.call([binary,"/system/bin","ClassProbeMain"],env=env,stdout=f,stderr=subprocess.STDOUT)
'''
    print("DEX", await send(8,"sound_direction_probe.dex",DEX.read_bytes(),25))
    print("RUNNER", await send(8,"weina_probe_runner.py",runner.encode(),25))
    print("RUN", await send(10,"weina_probe_runner.py",None,45))

if __name__=="__main__":
    asyncio.run(main())
