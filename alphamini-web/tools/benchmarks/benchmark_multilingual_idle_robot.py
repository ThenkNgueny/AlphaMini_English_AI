import socket,json,urllib.request,time
ip='192.168.52.222'; port=8771
s=socket.socket();s.settimeout(.8);rc=s.connect_ex((ip,8800));s.close();print('tcp',rc)
if rc==0:
 payload={'name':'Edu_EAA007UBT10000285','address':ip,'port':8800,'type':'','server':''}
 req=urllib.request.Request(f'http://127.0.0.1:{port}/api/connect',data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'},method='POST')
 with urllib.request.urlopen(req,timeout=20) as r: print('connect',r.read().decode())
 time.sleep(.5)
 payload={'time_limit_ms':2500,'initial_prompt':'Đồng Nai City, Đồng Nai, Biên Hòa, DNTU, Vietnam, Việt Nam'}
 req=urllib.request.Request(f'http://127.0.0.1:{port}/api/speech/recognise-multilingual',data=json.dumps(payload,ensure_ascii=False).encode('utf-8'),headers={'Content-Type':'application/json'},method='POST')
 t=time.time()
 with urllib.request.urlopen(req,timeout=30) as r: result=json.loads(r.read() or b'{}')
 print(json.dumps({'wall_s':round(time.time()-t,3),'result':result},ensure_ascii=False,indent=2))
