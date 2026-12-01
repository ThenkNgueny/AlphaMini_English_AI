from pathlib import Path
import json, shutil
p=Path(r'D:\KB\tools\gemini-web2api\config-alphamini.json')
bak=p.with_name('config-alphamini.pre-fast.json')
if not bak.exists(): shutil.copy2(p,bak)
d=json.loads(p.read_text(encoding='utf-8-sig'))
d['retry_attempts']=1
d['retry_delay_sec']=0.2
d['request_timeout_sec']=35
d['temporary_chats']=True
p.write_text(json.dumps(d,indent=2),encoding='utf-8')
print({k:d.get(k) for k in ['retry_attempts','retry_delay_sec','request_timeout_sec','temporary_chats','default_model']})
print('backup=',bak)
