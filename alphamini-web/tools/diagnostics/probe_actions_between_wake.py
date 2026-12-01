import json, urllib.request, urllib.error, time
base='http://127.0.0.1:8771'

def post(path,payload={}):
    req=urllib.request.Request(base+path,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'},method='POST')
    with urllib.request.urlopen(req,timeout=5) as r:return json.loads(r.read() or b'{}')
try:
    print('stop=',post('/api/speech/stop'))
except Exception as e:
    print('stop_error=',repr(e))
for attempt in range(6):
    try:
        with urllib.request.urlopen(base+'/api/actions',timeout=8) as r:d=json.loads(r.read() or b'{}')
        print('count=',len(d.get('actions') or []))
        for x in d.get('actions') or []:
            print(json.dumps(x,ensure_ascii=False))
        break
    except urllib.error.HTTPError as e:
        print('attempt',attempt,'http',e.code,e.read().decode('utf-8','replace'))
        time.sleep(.08)
    except Exception as e:
        print('attempt',attempt,'err',repr(e)); time.sleep(.08)
