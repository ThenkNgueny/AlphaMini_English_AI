import sys,asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
sys.path.insert(0,r'D:\KB\english-robot-rag\alphamini-web\sdk')
from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool
MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
script=r'''import socket,subprocess,json,time,os
path='/data/data/com.termux/files/home/camera_bridge.dex'
s=socket.socket();s.settimeout(8);s.connect(('192.168.52.13',8898));d=b''
while True:
 x=s.recv(65536)
 if not x:break
 d+=x
s.close();open(path,'wb').write(d)
env=os.environ.copy();env['PATH']='/system/bin:/system/xbin:/data/data/com.termux/files/usr/bin';env['CLASSPATH']=path+':/system/priv-app/VideoLive/VideoLive.apk'
out={'dex_len':len(d)}
try:
 p=subprocess.run(['/system/bin/app_process','/system/bin','com.chatgpt.CameraBridge'],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=20)
 out['bridge']={'code':p.returncode,'out':p.stdout.decode('utf-8','replace')[:30000]}
except Exception as e:out['bridge']={'exc':repr(e)}
time.sleep(18)
try:
 p=subprocess.run(['logcat','-d','-t','1400'],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=20)
 txt=p.stdout.decode('utf-8','replace')
 keys=['startavatar','videomanagerimpl','createroom','oncamerapreview','videolive','ilive','login im','cameraenable','getiminfo','roomid','androidruntime']
 out['log']='\n'.join([x for x in txt.splitlines() if any(k in x.lower() for k in keys)][-700:])
except Exception as e:out['log']='ERR:'+repr(e)
s=socket.socket();s.settimeout(5);s.connect(('192.168.52.13',8899));s.sendall(json.dumps(out,ensure_ascii=False).encode());s.close()
'''
name='chatgpt_run_camera_bridge_tcp.py'
print(Tool.upload_script(1,robot_id='0291',file_name=name,content=script.encode()))
print(Tool.upload_script(3,robot_id='0291',file_name=name))
