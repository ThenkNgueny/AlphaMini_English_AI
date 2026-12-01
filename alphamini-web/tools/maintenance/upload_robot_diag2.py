import sys, asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
sys.path.insert(0, r'D:\KB\english-robot-rag\alphamini-web\sdk')
from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool
MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
script=r'''import socket,subprocess,json
cmds={
'ps':'/system/bin/ps -A',
'pkg':'/system/bin/dumpsys package com.ubt.mini.videolive',
'camera':'/system/bin/dumpsys media.camera',
'activity':'/system/bin/dumpsys activity services com.ubt.mini.videolive',
'procs':"/system/bin/ps | /system/bin/grep -i -E 'videolive|camera|qals|tencent'"
}
out={}
for k,c in cmds.items():
 try: out[k]=subprocess.check_output(c,shell=True,stderr=subprocess.STDOUT,timeout=12).decode('utf-8','replace')[:50000]
 except Exception as e: out[k]='ERR:'+repr(e)
s=socket.socket();s.settimeout(5);s.connect(('192.168.52.13',8899));s.sendall(json.dumps(out,ensure_ascii=False).encode());s.close()
'''
name='chatgpt_camera_diag2.py'
print('U',Tool.upload_script(1,robot_id='0291',file_name=name,content=script.encode()))
print('R',Tool.upload_script(3,robot_id='0291',file_name=name))
