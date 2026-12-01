import sys, asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
sys.path.insert(0, r'D:\KB\english-robot-rag\alphamini-web\sdk')
from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool
MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
script=r'''import socket,subprocess,json,time
out={}
def run(c,t=12):
    try:return subprocess.check_output(c,shell=True,stderr=subprocess.STDOUT,timeout=t).decode('utf-8','replace')
    except Exception as e:return 'ERR:'+repr(e)
out['start']=run('/system/bin/am start -W -n com.ubt.mini.videolive/.Test2Activity')
time.sleep(1)
out['tab']=run('/system/bin/input keyevent 61')
out['enter']=run('/system/bin/input keyevent 66')
time.sleep(8)
out['log']=run("/system/bin/logcat -d -t 500 | /system/bin/grep -i -E 'startAvatar|VideoManagerImpl|createRoom|camera|wll|videolive|iLive'",20)[-50000:]
s=socket.socket();s.settimeout(5);s.connect(('192.168.52.13',8899));s.sendall(json.dumps(out,ensure_ascii=False).encode());s.close()
'''
name='chatgpt_trigger_videolive.py'
print('U',Tool.upload_script(1,robot_id='0291',file_name=name,content=script.encode()))
print('R',Tool.upload_script(3,robot_id='0291',file_name=name))
