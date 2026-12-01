import sys, asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
sys.path.insert(0, r'D:\KB\english-robot-rag\alphamini-web\sdk')
from mini import mini_sdk as MiniSdk
import mini.pkg_tool as Tool
MiniSdk.set_robot_type(MiniSdk.RobotType.EDU)
cmd = r'''python -c "import socket,subprocess; q='id; echo __VIDEO__; ls -l /dev/video* 2>/dev/null; echo __PKG__; pm path com.ubt.mini.videolive 2>/dev/null; echo __PROC__; ps | grep -i -E videolive\|camera\|tencent\|qals | head -30; echo __CAM__; dumpsys media.camera 2>/dev/null | head -100'; d=subprocess.check_output(q,shell=True,stderr=subprocess.STDOUT); s=socket.socket(); s.connect(('192.168.52.13',8899)); s.sendall(d); s.close()"'''
Tool.run_py_pkg(cmd, robot_id='0291', debug=True)
