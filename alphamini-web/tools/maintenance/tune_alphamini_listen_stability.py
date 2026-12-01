from pathlib import Path
import json, shutil, time

# Tune wake window for fewer SDK start/stop cycles.
cfg=Path(r'D:\KB\english-robot-rag\alphamini-web\config\assistant.json')
bak=cfg.with_name('assistant.pre-listen-stability.json')
if not bak.exists(): shutil.copy2(cfg,bak)
d=json.loads(cfg.read_text(encoding='utf-8-sig'))
d['wake_window_ms']=15000
cfg.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')
print('WAKE_WINDOW_MS',d['wake_window_ms'])

# Add a small re-arm pause only after a normal no-speech window.
b=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bbak=b.with_name('bridge.pre-listen-rearm.py')
if not bbak.exists(): shutil.copy2(b,bbak)
s=b.read_text(encoding='utf-8-sig')
needle='''            if stop_event.is_set():\n                break\n            if not heard:\n                continue\n            wake_source = _assistant_wake_source_from_heard(heard, wake_word, wake_mode)\n'''
repl='''            if stop_event.is_set():\n                break\n            if not heard:\n                if stop_event.wait(0.15):\n                    break\n                continue\n            wake_source = _assistant_wake_source_from_heard(heard, wake_word, wake_mode)\n'''
if needle not in s: raise SystemExit('no-speech rearm marker not found')
s=s.replace(needle,repl,1)
b.write_text(s,encoding='utf-8')
print('REARM_PAUSE_PATCHED')

# Persist the last successful robot so app restarts try direct reconnect before depending on discovery.
# Seed it from the most recent known successful LAN identity seen in logs.
known=Path(r'D:\KB\english-robot-rag\alphamini-web\runtime\known_robots.json')
if not known.exists():
    payload={
      'schema':1,
      'robots':[{
        'name':'Edu_EAA007UBT10000314',
        'address':'192.168.52.248',
        'port':8800,
        'type':'',
        'server':'',
        'desired_connected':True,
        'updated_at':time.time()
      }]
    }
    known.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
print('KNOWN_ROBOT_FILE',known)
