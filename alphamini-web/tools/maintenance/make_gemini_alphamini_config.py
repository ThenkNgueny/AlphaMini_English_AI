from pathlib import Path
import json
src=Path(r'D:\KB\tools\gemini-web2api\config-openclaw.json')
d=json.loads(src.read_text(encoding='utf-8-sig'))
d['port']=8083
d['host']='127.0.0.1'
d['strip_system_messages']=False
d['strip_openclaw_user_context']=False
out=Path(r'D:\KB\tools\gemini-web2api\config-alphamini.json')
out.write_text(json.dumps(d,indent=2),encoding='utf-8')
print('WROTE',out)
print({k:d.get(k) for k in ['port','host','default_model','strip_system_messages','strip_openclaw_user_context']})
