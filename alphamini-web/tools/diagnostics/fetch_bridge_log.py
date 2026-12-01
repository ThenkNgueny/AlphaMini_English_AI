import sys,asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
sys.path.insert(0,r'D:\KB\english-robot-rag\alphamini-web\sdk')
from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool
MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
script=r'''import socket,subprocess,os
p=subprocess.run(['logcat','-d','-t','350'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=20)
data=p.stdout
s=socket.socket();s.settimeout(5);s.connect(('192.168.52.13',8899));s.sendall(data);s.close()
'''
name='chatgpt_fetch_bridge_log.py'
Tool.upload_script(1,robot_id='0291',file_name=name,content=script.encode())
Tool.upload_script(3,robot_id='0291',file_name=name)
