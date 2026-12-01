import json,urllib.request,urllib.error,time
assign=[(8771,'Edu_EAA007UBT10000313','192.168.52.170'),(8772,'Edu_EAA007UBT10000308','192.168.52.158'),(8773,'Edu_EAA007UBT10000319','192.168.52.12')]
for port,name,ip in assign:
    payload={'name':name,'address':ip,'port':8800,'type':'','server':''}
    req=urllib.request.Request(f'http://127.0.0.1:{port}/api/connect',data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'},method='POST')
    try:
        with urllib.request.urlopen(req,timeout=20) as r:
            body=json.loads(r.read() or b'{}')
        print(json.dumps({'worker':port,'ip':ip,'http':r.status,'connected':body.get('connected'),'error':body.get('error')},ensure_ascii=False))
    except urllib.error.HTTPError as e:
        print(json.dumps({'worker':port,'ip':ip,'http':e.code,'error':e.read().decode('utf-8','replace')},ensure_ascii=False))
    except Exception as e:
        print(json.dumps({'worker':port,'ip':ip,'error':str(e)},ensure_ascii=False))
