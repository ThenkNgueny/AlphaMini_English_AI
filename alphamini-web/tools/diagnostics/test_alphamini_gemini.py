import socket,json,time

def request(path, body=None, timeout=90):
    payload=b'' if body is None else json.dumps(body).encode('utf-8')
    method='GET' if body is None else 'POST'
    headers=[f'{method} {path} HTTP/1.1','Host: 127.0.0.1:8765','Connection: close']
    if body is not None:
        headers += ['Content-Type: application/json',f'Content-Length: {len(payload)}']
    raw=('\r\n'.join(headers)+'\r\n\r\n').encode()+payload
    s=socket.create_connection(('127.0.0.1',8765),5); s.settimeout(timeout); t=time.time(); s.sendall(raw); out=b''
    while True:
        try: chunk=s.recv(65536)
        except socket.timeout:
            print(path,'TIMEOUT',round(time.time()-t,1)); break
        if not chunk: break
        out+=chunk
    s.close(); head,_,data=out.partition(b'\r\n\r\n')
    print(path,'elapsed=',round(time.time()-t,2),'status=',head.split(b'\r\n')[0].decode(errors='replace') if head else 'NONE')
    print(data[:5000].decode('utf-8',errors='replace'))

request('/api/assistant/config')
request('/api/assistant/test',{},90)
