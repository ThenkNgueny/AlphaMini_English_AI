import json,urllib.request
rows=[]
for p in (8770,8771,8772,8773):
 try:
  with urllib.request.urlopen(f'http://127.0.0.1:{p}/api/status',timeout=3) as r:d=json.loads(r.read() or b'{}')
  rows.append({'port':p,'connected':d.get('connected'),'device':d.get('device'),'last_error':d.get('last_error')})
 except Exception as e: rows.append({'port':p,'error':str(e)})
print(json.dumps(rows,ensure_ascii=False,indent=2))
