import json
p=r'D:\KB\english-robot-rag\alphamini-web\config\assistant.json'
d=json.load(open(p,encoding='utf-8-sig'))
print('provider=',d.get('provider'))
print('wake_word=',d.get('wake_word'))
print('system_prompt=',repr(d.get('system_prompt'))[:500])
print('provider_profiles=')
for k,v in (d.get('provider_profiles') or {}).items():
 print(k,{x:y for x,y in v.items() if x in ('model','base_url')})
print('other_keys=',[k for k in d.keys() if k not in ('provider_keys','encrypted_api_keys','api_keys')])
