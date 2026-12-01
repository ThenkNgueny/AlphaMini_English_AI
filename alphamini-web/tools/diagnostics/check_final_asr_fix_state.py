import json,urllib.request
for p in (8770,8771,8772,8773):
 try:
  with urllib.request.urlopen(f'http://127.0.0.1:{p}/api/status',timeout=3) as r:d=json.loads(r.read() or b'{}')
  print(json.dumps({'port':p,'connected':d.get('connected'),'device':d.get('device'),'last_error':d.get('last_error')},ensure_ascii=False))
 except Exception as e: print(json.dumps({'port':p,'error':str(e)},ensure_ascii=False))
try:
 with urllib.request.urlopen('http://127.0.0.1:8798/health',timeout=3) as r: print('ASR',r.read().decode())
except Exception as e: print('ASR_ERROR',repr(e))
