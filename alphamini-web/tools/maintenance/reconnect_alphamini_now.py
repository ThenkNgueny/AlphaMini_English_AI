import json, urllib.request, urllib.error, time
base='http://127.0.0.1:8770'
payload={'name':'Edu_EAA007UBT10000314','address':'192.168.52.248','port':8800,'type':'','server':''}
req=urllib.request.Request(base+'/api/connect',data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'},method='POST')
try:
    with urllib.request.urlopen(req,timeout=20) as r:
        print('CONNECT',r.status,r.read().decode('utf-8','replace'))
except urllib.error.HTTPError as e:
    print('CONNECT_HTTP',e.code,e.read().decode('utf-8','replace'))
except Exception as e:
    print('CONNECT_ERR',type(e).__name__,str(e))
time.sleep(1)
try:
    with urllib.request.urlopen(base+'/api/status',timeout=5) as r:
        print('STATUS',r.status,r.read().decode('utf-8','replace'))
except Exception as e:
    print('STATUS_ERR',type(e).__name__,str(e))
