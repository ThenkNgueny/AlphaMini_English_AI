from pathlib import Path
import json
p=Path(r'D:\KB\english-robot-rag\alphamini-web\config\assistant.json')
d=json.loads(p.read_text(encoding='utf-8-sig'))
print('current command_window_ms=',d.get('command_window_ms'))
print('current wake_window_ms=',d.get('wake_window_ms'))
print('current max_reply_chars=',d.get('max_reply_chars'))
print('prompt_chars=',len(str(d.get('system_prompt') or '')))
print('prompt=',repr(str(d.get('system_prompt') or '')))
