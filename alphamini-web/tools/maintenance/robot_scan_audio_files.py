import sys, asyncio
sys.path.insert(0, r'D:\KB\english-robot-rag\alphamini-web\.venv\Lib\site-packages')
asyncio.set_event_loop(asyncio.new_event_loop())
from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool
MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
py = "import os,json,urllib.request; rows=[]; exts=('.wav','.amr','.mp3','.pcm','.m4a','.aac','.ogg'); [(rows.append((os.path.getmtime(os.path.join(root,f)),os.path.getsize(os.path.join(root,f)),os.path.join(root,f)))) for root,ds,fs in os.walk('/sdcard') for f in fs if f.lower().endswith(exts)]; rows=sorted(rows,reverse=True)[:80]; data=json.dumps(rows).encode(); req=urllib.request.Request('http://192.168.52.13:8799/audio-list',data=data,headers={'Content-Type':'application/json'},method='POST'); urllib.request.urlopen(req,timeout=8).read()"
cmd = 'python -c "' + py.replace('"','\\"') + '"'
Tool.run_py_pkg(cmd, robot_id='0295', debug=True)
