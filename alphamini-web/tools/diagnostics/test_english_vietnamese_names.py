import sys, json, time
sys.path.insert(0, r'D:\KB\english-robot-rag\alphamini-web\backend')
import bridge
print('LOCAL')
for q in ['Bạn làm được gì?', 'Bạn tên gì?', 'Xin chào']:
    print(json.dumps({'q':q,'reply':bridge._assistant_builtin_reply(q)},ensure_ascii=True))
print('GEMINI')
for q in ['Bạn biết Đồng Nai City không?', 'Tell me about Đại học Công nghệ Đồng Nai.']:
    t=time.time()
    try:
        reply,meta=bridge._assistant_generate(q,[])
        print(json.dumps({'q':q,'reply':reply,'provider':meta.get('provider'),'model':meta.get('model'),'elapsed_s':round(time.time()-t,2)},ensure_ascii=True))
    except Exception as e:
        print(json.dumps({'q':q,'error':type(e).__name__+': '+str(e),'elapsed_s':round(time.time()-t,2)},ensure_ascii=True))
