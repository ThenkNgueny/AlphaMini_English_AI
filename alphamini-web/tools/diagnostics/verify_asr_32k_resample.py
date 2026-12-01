import json, urllib.request, time
base='http://127.0.0.1:8798'
def post(path,data,ctype='application/json'):
 req=urllib.request.Request(base+path,data=data,headers={'Content-Type':ctype},method='POST')
 with urllib.request.urlopen(req,timeout=15) as r:return json.loads(r.read() or b'{}')
prep=post('/prepare',json.dumps({'expected_ip':'127.0.0.1','initial_prompt':'Đồng Nai City, Đồng Nai, Biên Hòa, DNTU'}).encode('utf-8'))
token=prep['token']
audio=open(r'D:\KB\tools\alphamini_record_probe.pcm','rb').read()
post('/ingest/'+token,audio,'application/octet-stream')
with urllib.request.urlopen(base+'/result/'+token,timeout=5) as r:result=json.loads(r.read() or b'{}')
print(json.dumps(result,ensure_ascii=False,indent=2))
