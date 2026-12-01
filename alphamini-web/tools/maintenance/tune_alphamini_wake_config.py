from pathlib import Path
import json,shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\config\assistant.json')
bak=p.with_name('assistant.pre-wake-fix.json')
if not bak.exists(): shutil.copy2(p,bak)
d=json.loads(p.read_text(encoding='utf-8-sig'))
d['wake_word']='hello mini'
d['wake_mode']='strict_phrase'
d['wake_window_ms']=5000
p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')
print({k:d.get(k) for k in ['wake_word','wake_mode','wake_window_ms','command_window_ms']})
print('backup=',bak)
