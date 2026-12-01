import json, urllib.request
req=urllib.request.Request('http://127.0.0.1:8766/api/bluetooth/scan',data=b'{}',headers={'Content-Type':'application/json'},method='POST')
with urllib.request.urlopen(req,timeout=25) as r:
    data=json.loads(r.read() or b'{}')
for d in data.get('devices') or []:
    name=str(d.get('name') or '')
    uuids=d.get('service_uuids') or d.get('uuids') or []
    if name and name!='(unnamed BLE device)' or any(x for x in uuids):
        print(json.dumps({'name':name,'address':d.get('address'),'rssi':d.get('rssi'),'service_uuids':uuids},ensure_ascii=False))
