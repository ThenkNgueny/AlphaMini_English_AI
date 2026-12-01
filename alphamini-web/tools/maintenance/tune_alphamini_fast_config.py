from pathlib import Path
import json, shutil
cfg=Path(r'D:\KB\english-robot-rag\alphamini-web\config\assistant.json')
bak=cfg.with_name('assistant.pre-fast-response.json')
if not bak.exists(): shutil.copy2(cfg,bak)
d=json.loads(cfg.read_text(encoding='utf-8-sig'))
d['command_window_ms']=4000
d['max_reply_chars']=180
d['system_prompt']='You are Mini, an Alpha Mini robot assistant at AIBOT DNTU. Reply in the user\'s language with one short natural sentence, at most 20 words. No markdown. Be accurate and concise.'
cfg.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')
print('CONFIG_UPDATED')
print('command_window_ms=',d['command_window_ms'])
print('max_reply_chars=',d['max_reply_chars'])
print('prompt_chars=',len(d['system_prompt']))
print('backup=',bak)
