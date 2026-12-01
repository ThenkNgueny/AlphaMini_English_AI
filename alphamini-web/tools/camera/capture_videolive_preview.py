import sys, asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
sys.path.insert(0, r'D:\KB\english-robot-rag\alphamini-web\sdk')
from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool
MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
script=r'''import socket,subprocess,time,os

def run(c,t=15):
    try:
        p=subprocess.run(c,shell=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=t)
        return p.returncode,p.stdout.decode('utf-8','replace')
    except Exception as e:return -999,repr(e)
run('am start -W -n com.ubt.mini.videolive/.TestActivity')
time.sleep(1.5)
run('am start -W -n com.ubt.mini.videolive/.Test2Activity')
time.sleep(1.5)
env='PATH=/system/bin:/system/xbin:/data/data/com.termux/files/usr/bin '
run(env+'/system/bin/input keyevent 61')
time.sleep(.3)
run(env+'/system/bin/input keyevent 23')
time.sleep(.5)
run(env+'/system/bin/input keyevent 66')
time.sleep(12)
run(env+'/system/bin/input keyevent 4')
time.sleep(1.5)
run(env+'/system/bin/screencap -p /sdcard/robot_cam.png',20)
try:data=open('/sdcard/robot_cam.png','rb').read()
except Exception:data=b''
s=socket.socket();s.settimeout(8);s.connect(('192.168.52.13',8899));s.sendall(data);s.close()
'''
name='chatgpt_capture_videolive_preview.py'
print('U',Tool.upload_script(1,robot_id='0291',file_name=name,content=script.encode()))
print('R',Tool.upload_script(3,robot_id='0291',file_name=name))
