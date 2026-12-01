import socket,json
body=json.dumps({'model':'gemini-3.6-flash','messages':[{'role':'user','content':'Reply exactly: OK'}],'stream':False}).encode()
req=(f'POST /v1/chat/completions HTTP/1.1\r\nHost: 127.0.0.1:8081\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n').encode()+body
s=socket.create_connection(('127.0.0.1',8081),10); s.sendall(req); out=b''
while True:
 x=s.recv(65536)
 if not x: break
 out+=x
s.close()
head,_,data=out.partition(b'\r\n\r\n')
print(head.split(b'\r\n')[0].decode(errors='replace'))
print(data[:3000].decode(errors='replace'))
