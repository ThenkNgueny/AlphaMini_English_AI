import sys,asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
sys.path.insert(0,r'D:\KB\english-robot-rag\alphamini-web\sdk')
from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool
MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
script=r'''import socket,subprocess,os,time,json,traceback
out={}
try:
 env=os.environ.copy();env['PATH']='/system/bin:/system/xbin:/data/data/com.termux/files/usr/bin'
 try: subprocess.run(['logcat','-c'],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=8)
 except Exception as e: out['logclear']=repr(e)
 path='/data/data/com.termux/files/home/camera_bridge.dex'
 s=socket.socket();s.settimeout(8);s.connect(('192.168.52.13',8898));d=b''
 while True:
  x=s.recv(65536)
  if not x:break
  d+=x
 s.close();open(path,'wb').write(d);out['dex_len']=len(d)
 env['CLASSPATH']=path+':/system/priv-app/VideoLive/VideoLive.apk'
 p=subprocess.run(['/system/bin/app_process','/system/bin','com.chatgpt.CameraBridge'],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=15)
 out['bridge']={'code':p.returncode,'out':p.stdout.decode('utf-8','replace')}
 time.sleep(28)
 p=subprocess.run(['logcat','-d','-v','time'],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=20)
 out['log']=p.stdout.decode('utf-8','replace')[-160000:]
 try:
  p2=subprocess.run(['/system/bin/ps'],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=8)
  out['ps']='\n'.join([x for x in p2.stdout.decode('utf-8','replace').splitlines() if 'videolive' in x.lower() or 'camera' in x.lower() or 'qals' in x.lower()])
 except Exception as e: out['ps']='ERR:'+repr(e)
except Exception:
 out['fatal']=traceback.format_exc()
try:
 data=json.dumps(out,ensure_ascii=False).encode('utf-8')
 s=socket.socket();s.settimeout(8);s.connect(('192.168.52.13',8901));s.sendall(data if data else b'EMPTY');s.close()
except Exception: pass
'''
name='chatgpt_run_camera_avatar_responder.py'
print('U',Tool.upload_script(1,robot_id='0291',file_name=name,content=script.encode()))
print('R',Tool.upload_script(3,robot_id='0291',file_name=name))
