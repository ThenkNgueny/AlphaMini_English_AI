import sys
sys.path.insert(0,r'D:\KB\english-robot-rag\alphamini-web\backend')
import bridge
for ip in ['192.168.52.30','192.168.52.251']:
 print(ip, bridge._robot_id('anything',ip,8800))
