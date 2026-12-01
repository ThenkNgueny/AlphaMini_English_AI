import sys, asyncio
sys.path.insert(0, r'D:\KB\english-robot-rag\alphamini-web\.venv\Lib\site-packages')
asyncio.set_event_loop(asyncio.new_event_loop())
from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool
MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
cmd = "python -c \"import urllib.request; urllib.request.urlopen('http://192.168.52.13:8799/robot0295', timeout=5).read()\""
Tool.run_py_pkg(cmd, robot_id='0295', debug=True)
