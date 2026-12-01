import asyncio, sys, os, json, time
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION","python")
sys.path.insert(0,r"D:\KB\english-robot-rag\alphamini-web\sdk")
from mini import mini_sdk as MiniSdk
from mini.dns.dns_browser import WiFiDevice
from mini.apis.api_setup import StartRunProgram, StopRunProgram

async def main():
    MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
    d=WiFiDevice(name="Edu_EAA007UBT10000313",address="192.168.52.174",port=8800,s_type="",server="")
    ok=await MiniSdk.connect(d)
    print("CONNECT",ok)
    if ok:
        try:
            r=await StartRunProgram().execute()
            print("ENTER",r)
            await asyncio.sleep(1)
            q=await StopRunProgram().execute()
            print("QUIT",q)
        except Exception as e:
            print("HANDSHAKE_ERR",repr(e))
        await asyncio.sleep(1)
        await MiniSdk.release()
        print("RELEASED")
asyncio.run(main())
