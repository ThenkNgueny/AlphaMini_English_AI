import sys
sys.path.insert(0, r'D:\KB\english-robot-rag\alphamini-web\backend')
import bridge
for t in ["What's your name?", "What's the name?", "Do you know?", "Can you tell?"]:
    print(t, '=>', bridge._assistant_builtin_reply(t), 'cacheable=', bridge._assistant_cacheable(t))
print('cache_file=', open(r'D:\KB\english-robot-rag\alphamini-web\runtime\assistant_reply_cache.json', encoding='utf-8').read().strip())
