import sys, asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
sys.path.insert(0, r'D:\KB\english-robot-rag\alphamini-web\sdk')
from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool
MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
script=r'''import socket,subprocess,time,json,os
out={}
def run(k,c,t=15):
 try:
  p=subprocess.run(c,shell=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=t)
  out[k]={'code':p.returncode,'out':p.stdout.decode('utf-8','replace')[:20000]}
 except Exception as e: out[k]={'exc':repr(e)}
run('testactivity','am start -W -n com.ubt.mini.videolive/.TestActivity');time.sleep(1)
run('test2','am start -W -n com.ubt.mini.videolive/.Test2Activity');time.sleep(1)
env='PATH=/system/bin:/system/xbin:/data/data/com.termux/files/usr/bin '
run('tab',env+'/system/bin/input keyevent 61')
run('center',env+'/system/bin/input keyevent 23')
run('enter',env+'/system/bin/input keyevent 66')
time.sleep(8)
run('ps',env+'/system/bin/ps')
run('wm',env+'/system/bin/wm size')
run('screencap',env+'/system/bin/screencap -p /sdcard/robot_cam.png',20)
out['screen_exists']=os.path.exists('/sdcard/robot_cam.png')
out['screen_size']=os.path.getsize('/sdcard/robot_cam.png') if os.path.exists('/sdcard/robot_cam.png') else -1
run('log','logcat -d -t 500',20)
out['log']['out']=out['log'].get('out','')[-40000:]
s=socket.socket();s.settimeout(5);s.connect(('192.168.52.13',8899));s.sendall(json.dumps(out,ensure_ascii=False).encode());s.close()
'''
name='chatgpt_diag_videolive_sequence.py'
Tool.upload_script(1,robot_id='0291',file_name=name,content=script.encode())
Tool.upload_script(3,robot_id='0291',file_name=name)
