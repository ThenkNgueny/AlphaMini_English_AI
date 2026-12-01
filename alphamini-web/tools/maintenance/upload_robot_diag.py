import sys, asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
sys.path.insert(0, r'D:\KB\english-robot-rag\alphamini-web\sdk')
from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool
MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
script = r'''import os, socket, json, glob, subprocess
info = {}
info['cwd'] = os.getcwd()
info['video_nodes'] = glob.glob('/dev/video*')
info['dev_camera_like'] = [x for x in os.listdir('/dev') if 'video' in x.lower() or 'camera' in x.lower()][:100]
for cmd,name in [
    ('id','id'),
    ('pm path com.ubt.mini.videolive','pkg'),
    ("ps | grep -i -E 'videolive|camera|tencent|qals'",'proc'),
    ('dumpsys media.camera','camera_dump')]:
    try:
        info[name] = subprocess.check_output(cmd, shell=True, stderr=subprocess.STDOUT, timeout=8).decode('utf-8','replace')[:20000]
    except Exception as e:
        info[name] = 'ERR:'+repr(e)
s = socket.socket(); s.settimeout(5); s.connect(('192.168.52.13',8899)); s.sendall(json.dumps(info,ensure_ascii=False).encode('utf-8')); s.close()
'''
name='chatgpt_camera_diag.py'
print('UPLOAD', Tool.upload_script(1, robot_id='0291', file_name=name, content=script.encode('utf-8')))
print('RUN', Tool.upload_script(3, robot_id='0291', file_name=name))
