from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\workers\windows_alpha_worker.py')
bak=p.with_name('windows_alpha_worker.pre-sticky-assignment.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')
old='''    if ALPHA_ROBOT_IP:\n        candidates.append({"name": ALPHA_TARGET_EDU or "Alpha Mini", "address": ALPHA_ROBOT_IP, "port": ALPHA_SDK_TCP_PORT})\n    try:\n        for item in discover():\n            if item.get("stale"):\n                continue\n            candidates.append(item)\n    except Exception as exc:\n        log.debug("Auto-connect discovery failed: %s", exc)\n'''
new='''    if ALPHA_ROBOT_IP:\n        candidates.append({"name": ALPHA_TARGET_EDU or "Alpha Mini", "address": ALPHA_ROBOT_IP, "port": ALPHA_SDK_TCP_PORT})\n    # In bridge-managed multi-robot mode AUTO_CONNECT is disabled. A worker is\n    # sticky to the exact address explicitly assigned through /api/connect and\n    # may only reconnect that address. Never roam to another discovered robot.\n    if AUTO_CONNECT:\n        try:\n            for item in discover():\n                if item.get("stale"):\n                    continue\n                candidates.append(item)\n        except Exception as exc:\n            log.debug("Auto-connect discovery failed: %s", exc)\n'''
if old not in s: raise SystemExit('auto connect candidate block missing')
s=s.replace(old,new,1)
# Persist explicit target before attempting handshake so reconnect stays sticky even after a failed first attempt.
needle='''            try:\n                with lock:\n                    state["auto_connect_paused"] = False\n                ok = connect(device)\n'''
repl='''            try:\n                with lock:\n                    state["auto_connect_paused"] = False\n                    state["device"] = {\n                        "name": str(data.get("name") or "Alpha Mini"),\n                        "address": address,\n                        "port": ALPHA_SDK_TCP_PORT,\n                        "type": str(data.get("type") or ""),\n                        "server": str(data.get("server") or ""),\n                    }\n                ok = connect(device)\n'''
if needle not in s: raise SystemExit('api connect assignment marker missing')
s=s.replace(needle,repl,1)
p.write_text(s,encoding='utf-8')
print('STICKY_ASSIGNMENT_PATCHED')
print('BACKUP',bak)
