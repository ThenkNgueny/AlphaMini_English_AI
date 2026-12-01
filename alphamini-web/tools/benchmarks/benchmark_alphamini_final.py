import os,sys,time,json
root=r'D:\KB\english-robot-rag\alphamini-web'
sys.path.insert(0, os.path.join(root,'backend')); sys.path.insert(0, os.path.join(root,'sdk'))
os.environ['PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION']='python'
import bridge
fast=[]
for q in ['hello','bạn tên gì','cảm ơn']:
 t=time.perf_counter(); r=bridge._assistant_builtin_reply(q); fast.append({'q':q,'ms':round((time.perf_counter()-t)*1000,3),'reply':r['reply'] if r else None})
print(json.dumps({'fast':fast},ensure_ascii=True),flush=True)
t=time.time()
try:
 reply,meta=bridge._assistant_generate('What is the capital of Japan?', [])
 print(json.dumps({'gemini_ms':round((time.time()-t)*1000),'reply':reply,'model':meta.get('model')},ensure_ascii=True),flush=True)
except Exception as e:
 print(json.dumps({'gemini_ms':round((time.time()-t)*1000),'error':str(e)},ensure_ascii=True),flush=True)
