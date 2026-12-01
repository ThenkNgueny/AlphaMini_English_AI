from pathlib import Path
import json, shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-wake-long-window-fallback.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')
# Increase rearm pause slightly so firmware has time to complete StopSpeechRecognise.
s=s.replace('''            if not heard:\n                if stop_event.wait(0.15):\n                    break\n                continue\n''','''            if not heard:\n                if stop_event.wait(0.35):\n                    break\n                continue\n''',1)
# Parse multilingual HTTP error and fall back only when audio was not consumed.
old='''        except HTTPError as exc:\n            if exc.code not in {404, 503}:\n                log.warning("Multilingual ASR HTTP %s after command request", exc.code)\n                return ""\n            log.info("Multilingual ASR unavailable (HTTP %s); using robot ASR", exc.code)\n'''
new='''        except HTTPError as exc:\n            details: dict[str, Any] = {}\n            try:\n                details = json.loads(exc.read() or b"{}")\n            except Exception:\n                details = {}\n            captured = bool(details.get("captured"))\n            if captured:\n                log.warning(\n                    "Multilingual ASR HTTP %s after audio capture: %s",\n                    exc.code, details.get("error") or "unknown error",\n                )\n                return ""\n            log.info(\n                "Multilingual ASR unavailable before capture (HTTP %s); using robot ASR: %s",\n                exc.code, details.get("error") or "",\n            )\n'''
if old not in s: raise SystemExit('multilingual HTTP fallback block not found')
s=s.replace(old,new,1)
p.write_text(s,encoding='utf-8',newline='\n')
# Persist wake window.
cfg=Path(r'D:\KB\english-robot-rag\alphamini-web\config\assistant.json')
d=json.loads(cfg.read_text(encoding='utf-8-sig'))
d['wake_window_ms']=15000
cfg.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')
print('WAKE_WINDOW_MS',d['wake_window_ms'])
print('PATCHED',p)
print('BACKUP',bak)
