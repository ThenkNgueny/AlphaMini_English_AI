import sys, asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
sys.path.insert(0, r'D:\KB\english-robot-rag\alphamini-web\sdk')
from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool
MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
script=r'''import socket,subprocess,json,time,os
out={}
def run(c,t=12):
    try:
        p=subprocess.run(c,shell=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=t)
        return {'code':p.returncode,'out':p.stdout.decode('utf-8','replace')[:30000]}
    except Exception as e:return {'exc':repr(e)}
out['am_path']=run('which am')
out['start']=run('am start -W -n com.ubt.mini.videolive/.Test2Activity')
time.sleep(2)
out['input_abs']=run('/system/bin/input keyevent 61')
out['input_abs2']=run('/system/bin/input keyevent 66')
time.sleep(2)
out['log']=run("logcat -d -t 300 | grep -i -E 'Test2Activity|startAvatar|VideoManagerImpl|createRoom|videolive|wll'",20)
s=socket.socket();s.settimeout(5);s.connect(('192.168.52.13',8899));s.sendall(json.dumps(out,ensure_ascii=False).encode());s.close()
'''
name='chatgpt_launch_test2_wrapper.py'
Tool.upload_script(1,robot_id='0291',file_name=name,content=script.encode())
Tool.upload_script(3,robot_id='0291',file_name=name)
