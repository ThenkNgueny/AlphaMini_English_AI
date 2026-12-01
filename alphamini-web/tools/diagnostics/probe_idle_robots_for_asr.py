import socket,json
ips=['192.168.52.12','192.168.52.158','192.168.52.170','192.168.52.181','192.168.52.223','192.168.52.251','192.168.52.248']
for ip in ips:
 s=socket.socket();s.settimeout(.6)
 try: rc=s.connect_ex((ip,8800))
 except Exception as e: rc=str(e)
 finally: s.close()
 print(json.dumps({'ip':ip,'rc':rc,'open':rc==0}))
