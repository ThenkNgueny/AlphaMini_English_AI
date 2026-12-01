import socket,json,time
body=json.dumps({'model':'gemini-3.6-flash','messages':[{'role':'user','content':'Reply exactly: OK'}],'stream':True}).encode()
req=(f'POST /v1/chat/completions HTTP/1.1\r\nHost: 127.0.0.1:8081\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n').encode()+body
s=socket.create_connection(('127.0.0.1',8081),10); s.settimeout(120); s.sendall(req); start=time.time(); buf=b''
while True:
    try: x=s.recv(4096)
    except socket.timeout:
        print('TIMEOUT',round(time.time()-start,1),flush=True); break
    if not x: break
    buf+=x
    print(x.decode(errors='replace'),end='',flush=True)
    if b'[DONE]' in buf: break
s.close()
