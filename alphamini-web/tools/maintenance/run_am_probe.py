import sys,asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
sys.path.insert(0,r'D:\KB\english-robot-rag\alphamini-web\sdk')
from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool
MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
script=r'''import socket,subprocess,os
path='/data/data/com.termux/files/home/am_probe.dex'
s=socket.socket();s.settimeout(8);s.connect(('192.168.52.13',8898));d=b''
while True:
 x=s.recv(65536)
 if not x:break
 d+=x
s.close();open(path,'wb').write(d)
env=os.environ.copy();env['PATH']='/system/bin:/system/xbin:/data/data/com.termux/files/usr/bin';env['CLASSPATH']=path
try:
 p=subprocess.run(['/system/bin/app_process','/system/bin','com.chatgpt.AMProbe'],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=15)
 out=('CODE=%s\n'%p.returncode).encode()+p.stdout
except Exception as e:out=repr(e).encode()
s=socket.socket();s.settimeout(5);s.connect(('192.168.52.13',8899));s.sendall(out);s.close()
'''
name='chatgpt_run_am_probe.py'
Tool.upload_script(1,robot_id='0291',file_name=name,content=script.encode());Tool.upload_script(3,robot_id='0291',file_name=name)
