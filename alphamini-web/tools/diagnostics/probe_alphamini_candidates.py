import socket,json
ips=['192.168.52.170','192.168.52.251','192.168.52.158','192.168.52.12','192.168.52.30','192.168.52.223']
for ip in ips:
 s=socket.socket(); s.settimeout(0.8); rc=s.connect_ex((ip,8800)); s.close(); print(json.dumps({'ip':ip,'tcp8800':rc==0,'rc':rc}))
