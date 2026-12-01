from pathlib import Path
import json, shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\config\assistant.json')
bak=p.with_name('assistant.pre-gemini-web-direct.json')
if not bak.exists(): shutil.copy2(p,bak)
d=json.loads(p.read_text(encoding='utf-8-sig'))
d['provider']='custom'
profiles=d.setdefault('provider_profiles',{})
custom=profiles.setdefault('custom',{})
custom['model']='gemini-3.6-flash'
custom['base_url']='http://127.0.0.1:8081/v1'
d['wake_word']=str(d.get('wake_word') or 'hello mini')
p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')
print('UPDATED')
print('provider=',d['provider'])
print('custom.model=',custom['model'])
print('custom.base_url=',custom['base_url'])
print('wake_word=',d['wake_word'])
print('backup=',bak)
