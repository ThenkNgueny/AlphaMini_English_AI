from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-desired-connected-fix.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')
s=s.replace('bool(robot.get("desired_connected", True)) and AUTO_RECONNECT','bool(robot.get("desired_connected", False)) and AUTO_RECONNECT')
s=s.replace('bool(row.get("desired_connected", True)) and AUTO_RECONNECT','bool(row.get("desired_connected", False)) and AUTO_RECONNECT')
needle='''                "connected": connected_now,\n                "online": online_now,\n                "last_seen_at": last_seen_at,\n'''
repl='''                "connected": connected_now,\n                "online": online_now,\n                # Discovery alone never claims a worker. Explicit Connect or a\n                # remembered session sets this to True and owns reconnect.\n                "desired_connected": bool(previous.get("desired_connected", connected_now)),\n                "last_seen_at": last_seen_at,\n'''
if needle not in s: raise SystemExit('wifi desired insertion marker missing')
s=s.replace(needle,repl,1)
p.write_text(s,encoding='utf-8')
print('DESIRED_CONNECTED_FIX_PATCHED')
print('BACKUP',bak)
