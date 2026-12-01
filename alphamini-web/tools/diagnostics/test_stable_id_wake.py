import sys
sys.path.insert(0,r'D:\KB\english-robot-rag\alphamini-web\backend')
import bridge
print('id_A=',bridge._robot_id('A','192.168.52.251',8800))
print('id_Alpha=',bridge._robot_id('Alpha Mini','192.168.52.251',8800))
print('same_id=',bridge._robot_id('A','192.168.52.251',8800)==bridge._robot_id('Alpha Mini','192.168.52.251',8800))
print('wake_hello=',bridge._assistant_wake_source_from_heard('Hello.','hello mini','strict_phrase'))
print('wake_full=',bridge._assistant_wake_source_from_heard('Hello, Mini.','hello mini','strict_phrase'))
