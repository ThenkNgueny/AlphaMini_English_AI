import os,sys,time,json
root=r'D:\KB\english-robot-rag\alphamini-web'
sys.path.insert(0, os.path.join(root,'backend')); sys.path.insert(0, os.path.join(root,'sdk'))
os.environ['PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION']='python'
import bridge
t=time.time()
try:
 reply,meta=bridge._assistant_generate('What is the capital of France?', [])
 print(json.dumps({'elapsed_ms':round((time.time()-t)*1000),'reply':reply,'model':meta.get('model')},ensure_ascii=False),flush=True)
except Exception as e:
 print(json.dumps({'elapsed_ms':round((time.time()-t)*1000),'error':str(e)},ensure_ascii=False),flush=True)
