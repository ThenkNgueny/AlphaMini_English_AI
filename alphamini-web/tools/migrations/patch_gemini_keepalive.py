from pathlib import Path
import shutil
p=Path(r'D:\KB\tools\gemini-web2api\gemini_web2api.py')
bak=p.with_suffix(p.suffix+'.pre-keepalive.bak')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')
if 'import threading\n' not in s:
    s=s.replace('import binascii\n','import binascii\nimport threading\n',1)
if '_HTTPX_CLIENT_LOCK' not in s:
    marker='CONFIG = dict(DEFAULT_CONFIG)\n\n'
    helper='''CONFIG = dict(DEFAULT_CONFIG)\n\n_HTTPX_CLIENT = None\n_HTTPX_CLIENT_LOCK = threading.Lock()\n\ndef get_httpx_client():\n    global _HTTPX_CLIENT\n    if _HTTPX_CLIENT is not None:\n        return _HTTPX_CLIENT\n    with _HTTPX_CLIENT_LOCK:\n        if _HTTPX_CLIENT is None:\n            proxy = CONFIG.get("proxy")\n            transport = httpx.HTTPTransport(proxy=proxy) if proxy else None\n            limits = httpx.Limits(max_keepalive_connections=8, max_connections=16, keepalive_expiry=90.0)\n            _HTTPX_CLIENT = httpx.Client(\n                transport=transport,\n                timeout=CONFIG["request_timeout_sec"],\n                verify=True,\n                limits=limits,\n            )\n        return _HTTPX_CLIENT\n\n'''
    if marker not in s: raise SystemExit('CONFIG marker not found')
    s=s.replace(marker,helper,1)
old='''    prev_text = ""\n    transport = httpx.HTTPTransport(proxy=proxy) if proxy else None\n    with httpx.Client(transport=transport, timeout=CONFIG["request_timeout_sec"], verify=True) as client:\n        try:\n'''
new='''    prev_text = ""\n    client = get_httpx_client()\n    try:\n'''
if old not in s: raise SystemExit('httpx client block marker not found')
s=s.replace(old,new,1)
# Dedent the block that used to be under `with httpx.Client(...)` by four spaces.
start=s.index('    client = get_httpx_client()\n    try:\n') + len('    client = get_httpx_client()\n')
end=s.index('\n\n\ndef clean_gemini_text', start)
block=s[start:end]
lines=block.splitlines(True)
# First line `    try:` is already correct after replacement. Remaining lines are one level too deep.
out=[lines[0]]
for line in lines[1:]:
    out.append(line[4:] if line.startswith('    ') else line)
s=s[:start]+''.join(out)+s[end:]
p.write_text(s,encoding='utf-8')
print('PATCHED',p)
print('BACKUP',bak)
