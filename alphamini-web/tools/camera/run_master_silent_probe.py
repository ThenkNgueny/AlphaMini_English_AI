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

ROBOT="192.168.52.174"
DEX=ROOT/"tools"/"camera"/"master_silent_probe.dex"

async def send(cmd,filename,content=None,timeout=30):
    q=UploadScript();q.fileName=filename;q.createTime=int(time.time()*1000)
    if content is not None:q.content=content
    fr=msg_utils.build_request_msg(cmd,send_serial=int(time.time()*1000000)&0x7fffffff,request=q)
    async with websockets.connect(f"ws://{ROBOT}:8801",max_size=8*1024*1024) as ws:
        await ws.send(msg_utils.base64_encode(fr.SerializeToString())); end=time.time()+timeout
        while time.time()<end:
            raw=await asyncio.wait_for(ws.recv(),end-time.time());m=Message();m.ParseFromString(msg_utils.base64_decode(raw))
            if int(m.header.command)!=cmd: continue
            rr=UploadScriptResponse();rr.ParseFromString(m.bodyData)
            return int(rr.resultCode),str(rr.message or "")
    raise TimeoutError()

async def main():
    runner=r"""import subprocess,os
base='/storage/emulated/0/Android/data/com.ubt.pccodemao/files/pyscripts'
dex=base+'/master_silent_probe.dex'
log='/sdcard/master_silent_probe.log'
env=os.environ.copy()
env['PATH']='/system/bin:/system/xbin:/vendor/bin:'+env.get('PATH','')
env['CLASSPATH']=dex+':/system/priv-app/Sauron/Sauron.apk'
binary='/system/bin/app_process64' if os.path.exists('/system/bin/app_process64') else '/system/bin/app_process'
with open(log,'wb') as f:
    p=subprocess.Popen([binary,'/system/bin','MasterSilentProbe'],env=env,stdout=f,stderr=subprocess.STDOUT)
    try:p.wait(timeout=25)
    except Exception:
        p.terminate()
        try:p.wait(timeout=3)
        except Exception:p.kill()
print('probe_rc='+str(p.returncode))
"""
    print("DEX",await send(8,"master_silent_probe.dex",DEX.read_bytes(),25))
    print("RUNNER",await send(8,"master_silent_probe_runner.py",runner.encode(),25))
    print("RUN",await send(10,"master_silent_probe_runner.py",None,40))

if __name__=="__main__": asyncio.run(main())
