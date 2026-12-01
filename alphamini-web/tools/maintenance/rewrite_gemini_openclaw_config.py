from pathlib import Path
import json
p=Path(r'D:\KB\tools\gemini-web2api\config-openclaw.json')
data=json.loads(p.read_text(encoding='utf-8-sig'))
p.write_text(json.dumps(data,indent=2),encoding='utf-8')
print('REWRITTEN_UTF8_NO_BOM')
print('strip_system_messages=',data.get('strip_system_messages'))
print('strip_openclaw_user_context=',data.get('strip_openclaw_user_context'))
