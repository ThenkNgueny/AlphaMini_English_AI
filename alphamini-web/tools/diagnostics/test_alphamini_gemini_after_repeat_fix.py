import sys,time
sys.path.insert(0, r'D:\KB\english-robot-rag\alphamini-web\backend')
import bridge
q='What is 2 plus 2?'
t=time.time()
try:
    reply,meta=bridge._assistant_generate(q,[])
    print('elapsed=',round(time.time()-t,2))
    print('reply=',reply)
    print('provider=',meta.get('provider'))
    print('model=',meta.get('model'))
except Exception as e:
    print('elapsed=',round(time.time()-t,2))
    print('ERROR=',type(e).__name__,str(e))
