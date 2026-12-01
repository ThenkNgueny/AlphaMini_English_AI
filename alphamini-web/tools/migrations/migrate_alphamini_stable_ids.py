from pathlib import Path
import json, uuid, shutil, time
root=Path(r'D:\KB\english-robot-rag\alphamini-web\runtime')
kp=root/'known_robots.json'; tp=root/'assistant_targets.json'
known=json.loads(kp.read_text(encoding='utf-8')) if kp.exists() else {'robots':[]}
targets=json.loads(tp.read_text(encoding='utf-8')) if tp.exists() else {'targets':{}}
old=dict(targets.get('targets') or {})
new=dict(old)
for row in known.get('robots') or []:
    name=str(row.get('name') or 'Alpha Mini')
    address=str(row.get('address') or '').strip().lower()
    port=int(row.get('port') or 8800)
    if not address: continue
    old_id=str(uuid.uuid5(uuid.NAMESPACE_URL,f'alpha-mini:{name}|{address}|{port}'))
    new_id=str(uuid.uuid5(uuid.NAMESPACE_URL,f'alpha-mini:{address}|{port}'))
    enabled=bool(old.get(old_id, False) or (row.get('desired_connected') and True))
    if enabled:
        new[new_id]=True
    print(json.dumps({'address':address,'old_id':old_id,'new_id':new_id,'assistant_enabled':enabled},ensure_ascii=False))
if tp.exists(): shutil.copy2(tp,tp.with_name(f'assistant_targets.pre-stable-id-{int(time.time())}.json'))
tp.write_text(json.dumps({'schema':2,'targets':new},ensure_ascii=False,indent=2),encoding='utf-8')
