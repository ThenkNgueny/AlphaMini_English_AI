import sys,json
sys.path.insert(0,r'D:\KB\english-robot-rag\alphamini-web\backend')
import bridge
for q in ['Dance for me.','Please dance for me!','Can you dance?','Do a dance.','Dance to a random song.','Mini, dance for me.','Tell me about dancing']:
 print(json.dumps({'q':q,'match':bridge._assistant_builtin_reply(q)},ensure_ascii=False))
