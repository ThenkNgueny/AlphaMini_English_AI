import socket,json
body=json.dumps({'model':'gemini-3.6-flash','messages':[{'role':'user','content':'Reply exactly: OK'}],'stream':False}).encode()
req=(f'POST /v1/chat/completions HTTP/1.1\r\nHost: 127.0.0.1:8081\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n').encode()+body
s=socket.create_connection(('127.0.0.1',8081),10); s.settimeout(60); s.sendall(req); out=b''
while True:
 try: x=s.recv(65536)
 except socket.timeout:
  print('RECV_TIMEOUT'); break
 if not x: break
 out+=x
s.close()
head,_,data=out.partition(b'\r\n\r\n')
print(head.split(b'\r\n')[0].decode(errors='replace') if head else 'NO_HTTP_HEAD')
print(data[:4000].decode(errors='replace'))
