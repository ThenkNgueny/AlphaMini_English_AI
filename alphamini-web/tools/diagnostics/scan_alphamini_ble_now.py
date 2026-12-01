import json, urllib.request
url='http://127.0.0.1:8766/api/bluetooth/scan'
req=urllib.request.Request(url,data=b'{}',headers={'Content-Type':'application/json'},method='POST')
try:
    with urllib.request.urlopen(req,timeout=25) as r:
        data=json.loads(r.read() or b'{}')
    devices=data.get('devices') or []
    print('COUNT',len(devices))
    for d in devices[:30]:
        safe={k:d.get(k) for k in ('name','address','rssi','connected','type') if k in d}
        print(json.dumps(safe,ensure_ascii=False))
except Exception as e:
    print('ERROR',type(e).__name__,str(e))
