import sys, asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
sys.path.insert(0, r'D:\KB\english-robot-rag\alphamini-web\sdk')
from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool
MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
script=r'''import socket,subprocess,json,shutil,os
out={}
def run(c,t=8):
 try:
  p=subprocess.run(c,shell=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=t)
  return {'code':p.returncode,'out':p.stdout.decode('utf-8','replace')[:20000]}
 except Exception as e:return {'exc':repr(e)}
out['which_su']=shutil.which('su')
out['su_files']={p:os.path.exists(p) for p in ['/system/bin/su','/system/xbin/su','/sbin/su','/su/bin/su']}
out['id']=run('id')
out['su_id']=run('su -c id')
out['su0_id']=run('su 0 id')
s=socket.socket();s.settimeout(5);s.connect(('192.168.52.13',8899));s.sendall(json.dumps(out).encode());s.close()
'''
name='chatgpt_probe_root.py'
Tool.upload_script(1,robot_id='0291',file_name=name,content=script.encode())
Tool.upload_script(3,robot_id='0291',file_name=name)
