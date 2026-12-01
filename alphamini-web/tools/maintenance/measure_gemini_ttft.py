import socket,json,time,re
body=json.dumps({'model':'gemini-3.6-flash','messages':[{'role':'system','content':'You are Mini. Reply in one short sentence.'},{'role':'user','content':'What is the capital of France?'}],'stream':True},ensure_ascii=False).encode('utf-8')
req=(f'POST /v1/chat/completions HTTP/1.1\r\nHost: 127.0.0.1:8083\r\nContent-Type: application/json\r\nAccept: text/event-stream\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n').encode()+body
s=socket.create_connection(('127.0.0.1',8083),5); s.settimeout(60); s.sendall(req)
t0=time.time(); buf=b''; text=''; first=None; sentence=None
while True:
 x=s.recv(4096)
 if not x: break
 buf+=x
 while b'\n\n' in buf:
  block,buf=buf.split(b'\n\n',1)
  for line in block.splitlines():
   if not line.startswith(b'data:'): continue
   v=line[5:].strip()
   if v==b'[DONE]': break
   try: e=json.loads(v)
   except: continue
   choices=e.get('choices') or []
   if not choices: continue
   delta=(choices[0].get('delta') or {}).get('content')
   if delta:
    if first is None: first=time.time()-t0; print('FIRST_TOKEN_MS',round(first*1000),flush=True)
    text+=str(delta)
    m=re.match(r'(?s)^(.{12,180}?[.!?。！？])(?:\s|$)',text.strip())
    if m and sentence is None:
     sentence=time.time()-t0; print('FIRST_SENTENCE_MS',round(sentence*1000),flush=True); print('TEXT',m.group(1),flush=True); s.close(); raise SystemExit
print('DONE_MS',round((time.time()-t0)*1000)); print('TEXT',text)
