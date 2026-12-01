import sys, asyncio
sys.path.insert(0, r'D:\KB\english-robot-rag\alphamini-web\.venv\Lib\site-packages')
asyncio.set_event_loop(asyncio.new_event_loop())
from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool
MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
Tool.run_py_pkg("pwd; echo __SDCARD__; ls -la /sdcard 2>/dev/null | head -40", robot_id="0295", debug=True)
