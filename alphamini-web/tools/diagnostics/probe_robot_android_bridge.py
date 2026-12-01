import sys, asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
sys.path.insert(0, r'D:\KB\english-robot-rag\alphamini-web\sdk')
from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool
MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
script=r'''import os, socket, json, shutil, subprocess
names=['am','pm','cmd','input','logcat','app_process','service','dumpsys','sh','toybox','busybox','python','python3']
out={'path':os.environ.get('PATH'),'which':{n:shutil.which(n) for n in names}}
for d in ['/system/bin','/system/xbin','/vendor/bin','/data/data/com.termux/files/usr/bin']:
    try: out[d]=[x for x in os.listdir(d) if x in names or any(k in x.lower() for k in ['activity','camera','binder','app_process'])][:200]
    except Exception as e: out[d]='ERR:'+repr(e)
for c in ['pm path com.ubt.mini.videolive','pm list packages | head -20','cmd -l','service list | head -40']:
    try: out[c]=subprocess.check_output(c,shell=True,stderr=subprocess.STDOUT,timeout=8).decode('utf-8','replace')[:20000]
    except Exception as e: out[c]='ERR:'+repr(e)
s=socket.socket();s.settimeout(5);s.connect(('192.168.52.13',8899));s.sendall(json.dumps(out,ensure_ascii=False).encode());s.close()
'''
name='chatgpt_android_bridge_probe.py'
Tool.upload_script(1,robot_id='0291',file_name=name,content=script.encode())
Tool.upload_script(3,robot_id='0291',file_name=name)
