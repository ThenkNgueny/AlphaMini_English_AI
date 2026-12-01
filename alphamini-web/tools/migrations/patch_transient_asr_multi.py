from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-transient-asr-fix.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')
needle='''        if exc.code == 502 and sdk_status == "timeout":\n            return ""\n        # Do not mistake transport failure for silence. Let the assistant loop\n'''
repl='''        if exc.code == 502 and sdk_status == "timeout":\n            return ""\n        if exc.code == 502 and sdk_status == "send_failed":\n            # Some Alpha Mini firmware transiently rejects a new ASR start while\n            # the SDK WebSocket itself is still healthy. Verify transport before\n            # tearing down the robot session.\n            try:\n                worker_status = worker_request_at(slot["base_url"], "/api/status", timeout=1.5)\n            except Exception:\n                worker_status = {}\n            if worker_status.get("connected"):\n                log.info("Transient ASR send_failed on worker=%s; transport is still connected", slot.get("port"))\n                time.sleep(0.5)\n                return ""\n        # Do not mistake transport failure for silence. Let the assistant loop\n'''
if needle not in s: raise SystemExit('ASR transient marker not found')
s=s.replace(needle,repl,1)
# Preserve reconnect backoff and suppress repeated loss log spam.
needle='''        was_connected = bool(row.get("connected"))\n        row["connected"] = False\n'''
repl='''        was_connected = bool(row.get("connected"))\n        previous_health = str(row.get("health_state") or "").upper()\n        row["connected"] = False\n'''
if needle not in s: raise SystemExit('mark loss header missing')
s=s.replace(needle,repl,1)
s=s.replace('''            if current_next <= 0 or current_next > now:\n                row["next_reconnect_at"] = now\n''','''            if current_next <= 0:\n                row["next_reconnect_at"] = now\n''',1)
s=s.replace('''        changed = was_connected or str(row.get("health_state")) == "RECONNECTING"\n''','''        changed = was_connected or previous_health not in {"RECONNECTING", "OFFLINE"}\n''',1)
p.write_text(s,encoding='utf-8')
print('TRANSIENT_ASR_FIX_PATCHED')
print('BACKUP',bak)
