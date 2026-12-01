import sys,asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
sys.path.insert(0,r'D:\KB\english-robot-rag\alphamini-web\sdk')
from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool
MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
script=r'''import socket,subprocess,traceback
try:
 p=subprocess.run(['logcat','-d','-t','1200'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=20)
 data=p.stdout
except Exception:
 data=traceback.format_exc().encode()
try:
 s=socket.socket();s.settimeout(5);s.connect(('192.168.52.13',8900));s.sendall(data if data else b'EMPTY_LOG');s.close()
except Exception:pass
'''
name='chatgpt_fetch_current_camera_log.py'
print(Tool.upload_script(1,robot_id='0291',file_name=name,content=script.encode()))
print(Tool.upload_script(3,robot_id='0291',file_name=name))
