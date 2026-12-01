import sys,json
sys.path.insert(0,r'D:\KB\english-robot-rag\alphamini-web\backend')
import bridge
samples=[
 'Đồng Đồng, Đồng Đồng, Đồng Đồng, Đồng Đồng, Đồng Đồng, Đồng Đồng, Đồng Đồng, Đồng Đồng',
 'Đồng Nai, Đồng Nai, Đồng Nai, Đồng Nai, Đồng Nai, Đồng Nai, Đồng Nai',
 'Do you know Đồng Nai City?',
 'Tell me about Đại học Công nghệ Đồng Nai.',
 'Dance for me.'
]
for x in samples:
 print(json.dumps({'text':x,'reason':bridge._assistant_pathological_asr_reason(x)},ensure_ascii=False))
