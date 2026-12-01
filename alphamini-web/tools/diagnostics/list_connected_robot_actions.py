import json, urllib.request
url='http://127.0.0.1:8771/api/actions'
with urllib.request.urlopen(url,timeout=10) as r:
    d=json.loads(r.read() or b'{}')
a=d.get('actions') or []
print('count=',len(a))
for x in a[:500]:
    print(json.dumps(x,ensure_ascii=False))
