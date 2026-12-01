from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-prewarm-inventory.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')
# Constant.
needle='ALPHA_WORKER_POOL_SIZE = max(1, int(os.getenv("ALPHA_MINI_WORKER_POOL_SIZE", "16")))\n'
if 'ALPHA_WORKER_PREWARM_COUNT' not in s:
    s=s.replace(needle,needle+'ALPHA_WORKER_PREWARM_COUNT = max(1, min(int(os.getenv("ALPHA_MINI_WORKER_PREWARM_COUNT", "4")), ALPHA_WORKER_POOL_SIZE))\n',1)
# Register prewarmed workers in bridge inventory.
marker='''_worker_slots: dict[int, dict[str, Any]] = {\n    ALPHA_WORKER_PORT: {\n        "port": ALPHA_WORKER_PORT,\n        "base_url": ALPHA_WORKER_URL or f"http://127.0.0.1:{ALPHA_WORKER_PORT}",\n        "process": None,\n        "managed": False,\n        "robot_id": None,\n        "address": None,\n        "reserved": False,\n    }\n}\n'''
if '_prewarm_port' not in s:
    add=marker+'''for _prewarm_port in range(ALPHA_WORKER_POOL_START_PORT, ALPHA_WORKER_POOL_START_PORT + ALPHA_WORKER_PREWARM_COUNT):\n    if _prewarm_port in _worker_slots:\n        continue\n    _worker_slots[_prewarm_port] = {\n        "port": _prewarm_port,\n        "base_url": f"http://127.0.0.1:{_prewarm_port}",\n        "process": None,\n        "managed": True,\n        "robot_id": None,\n        "address": None,\n        "reserved": False,\n    }\n'''
    if marker not in s: raise SystemExit('worker slots marker missing')
    s=s.replace(marker,add,1)
# Auto resume when heartbeat sees a previously disconnected worker become live.
old='''def _sync_robot_connection_flags() -> None:\n    connected_by_address: dict[str, dict[str, Any]] = {}\n'''
new='''def _sync_robot_connection_flags() -> None:\n    auto_resume_ids: list[str] = []\n    connected_by_address: dict[str, dict[str, Any]] = {}\n'''
if old not in s: raise SystemExit('sync function marker missing')
s=s.replace(old,new,1)
needle='''            if slot:\n                robot["worker_port"] = slot["port"]\n                slot["robot_id"] = rid\n            else:\n                robot.pop("worker_port", None)\n\n\ndef run(coro):\n'''
repl='''            if slot:\n                robot["worker_port"] = slot["port"]\n                slot["robot_id"] = rid\n                if not was_connected:\n                    auto_resume_ids.append(rid)\n            else:\n                robot.pop("worker_port", None)\n    for rid in dict.fromkeys(auto_resume_ids):\n        threading.Thread(\n            target=lambda robot_id=rid: _maybe_auto_start_assistant(robot_id),\n            name=f"alpha-sync-auto-listen-{rid[:8]}",\n            daemon=True,\n        ).start()\n\n\ndef run(coro):\n'''
if needle not in s: raise SystemExit('sync tail marker missing')
s=s.replace(needle,repl,1)
p.write_text(s,encoding='utf-8')
print('PATCHED',p)
print('BACKUP',bak)
