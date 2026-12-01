from pathlib import Path
import json
p=Path(r'D:\KB\english-robot-rag\alphamini-web\config\assistant.json')
d=json.loads(p.read_text(encoding='utf-8-sig'))
c=d.setdefault('provider_profiles',{}).setdefault('custom',{})
c['model']='gemini-3.6-flash'
c['base_url']='http://127.0.0.1:8083/v1'
d['provider']='custom'
p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')
print('custom=',{k:c.get(k) for k in ('model','base_url')})
