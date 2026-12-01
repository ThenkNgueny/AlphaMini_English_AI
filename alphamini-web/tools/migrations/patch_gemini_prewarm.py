from pathlib import Path
import json,shutil
p=Path(r'D:\KB\tools\gemini-web2api\gemini_web2api.py')
bak=p.with_suffix(p.suffix+'.pre-prewarm.bak')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')
if '"prewarm": False' not in s:
    s=s.replace('    "strip_system_messages": False,\n','    "strip_system_messages": False,\n    "prewarm": False,\n',1)
if 'def warm_gemini_connection' not in s:
    marker='def clean_gemini_text(text: str, strip: bool = True) -> str:\n'
    helper='''def warm_gemini_connection():\n    if not HAS_HTTPX:\n        return\n    try:\n        client = get_httpx_client()\n        client.get(\n            "https://gemini.google.com/app",\n            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},\n            timeout=10.0,\n        )\n        log("Gemini connection pre-warmed")\n    except Exception as exc:\n        log(f"Gemini pre-warm skipped: {type(exc).__name__}")\n\n\n'''
    if marker not in s: raise SystemExit('warmup marker not found')
    s=s.replace(marker,helper+marker,1)
needle='''    hydrate_auth_bundle(CONFIG.get("cookie_file"))\n\n    class ThreadedServer(ThreadingMixIn, HTTPServer):\n'''
repl='''    hydrate_auth_bundle(CONFIG.get("cookie_file"))\n    if CONFIG.get("prewarm"):\n        threading.Thread(target=warm_gemini_connection, name="gemini-prewarm", daemon=True).start()\n\n    class ThreadedServer(ThreadingMixIn, HTTPServer):\n'''
if needle not in s: raise SystemExit('main warmup insertion marker not found')
s=s.replace(needle,repl,1)
p.write_text(s,encoding='utf-8')

cfg=Path(r'D:\KB\tools\gemini-web2api\config-alphamini.json')
d=json.loads(cfg.read_text(encoding='utf-8-sig'))
d['prewarm']=True
cfg.write_text(json.dumps(d,indent=2),encoding='utf-8')
print('PATCHED_PREWARM')
print('BACKUP',bak)
print('prewarm=',d['prewarm'])
