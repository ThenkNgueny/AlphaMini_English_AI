
import sys, asyncio
sys.path.insert(0, r'D:\KB\english-robot-rag\alphamini-web\.venv\Lib\site-packages')
asyncio.set_event_loop(asyncio.new_event_loop())
from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool
MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
py = "import os,json,urllib.request,time; rows=[]; target='record_1790652168265'; [(rows.append({'ath':os.path.join(root,f),'size':os.path.getsize(os.path.join(root,f)),'mtime':os.path.getmtime(os.path.join(root,f)}}) if target in f or time.time()-os.path.getmtime(os.path.join(root,f)(300 else None) for root,ds,fs in os.walk('/sdcard') for f in fs; data=json.dumps(rows).encode(); req=urllib.request.Request('http://192.168.52.13:8799/recent',data=data,headers={'Content-Type':'application/json'},method='POST'); urllib.request.urlopen(req,timeout=8).read()"
cmd='python -c "'+py.replace('"','\\"')+'"'
Tool.run_py_pkg(cmd, robot_id='0295', debug=True)
