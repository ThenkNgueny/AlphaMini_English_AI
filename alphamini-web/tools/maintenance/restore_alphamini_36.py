from pathlib import Path
import json
p=Path(r'D:\KB\english-robot-rag\alphamini-web\config\assistant.json')
d=json.loads(p.read_text(encoding='utf-8-sig'))
d['provider_profiles']['custom']['model']='gemini-3.6-flash'
p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')
print('RESTORED_MODEL',d['provider_profiles']['custom']['model'])
