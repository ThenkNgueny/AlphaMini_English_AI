import os,sys,asyncio,time
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION","python")
sys.path.insert(0,r"D:\KB\english-robot-rag\alphamini-web\sdk")
from mini.channels import msg_utils
from mini.pb2.pccodemao_message_pb2 import Message
from mini.tool.pb2.PyPi_AdbSwitch_pb2 import AdbSwitchRequest,AdbSwitchResponse
import websockets
ROBOT="192.168.52.174"
async def main():
    q=AdbSwitchRequest();q.open=True
    fr=msg_utils.build_request_msg(7,send_serial=int(time.time()*1000000)&0x7fffffff,request=q)
    async with websockets.connect(f"ws://{ROBOT}:8801",max_size=1024*1024) as ws:
        await ws.send(msg_utils.base64_encode(fr.SerializeToString()))
        end=time.time()+12
        while time.time()<end:
            raw=await asyncio.wait_for(ws.recv(),end-time.time())
            m=Message();m.ParseFromString(msg_utils.base64_decode(raw))
            if int(m.header.command)!=7: continue
            r=AdbSwitchResponse();r.ParseFromString(m.bodyData)
            print("ADB_SWITCH",bool(r.isSuccess),int(r.resultCode))
            return
        print("ADB_SWITCH_TIMEOUT")
asyncio.run(main())
