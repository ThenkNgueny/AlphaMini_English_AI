import json, urllib.request, urllib.error
req=urllib.request.Request('http://127.0.0.1:8770/api/speech/recognise',data=json.dumps({'time_limit_ms':3000,'asr_text':''}).encode(),headers={'Content-Type':'application/json'},method='POST')
try:
    with urllib.request.urlopen(req,timeout=25) as r:
        print('STATUS',r.status)
        print(r.read().decode('utf-8','replace'))
except urllib.error.HTTPError as e:
    print('HTTP',e.code)
    print(e.read().decode('utf-8','replace'))
except Exception as e:
    print(type(e).__name__,str(e))
