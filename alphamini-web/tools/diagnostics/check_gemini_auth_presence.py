import json
p=r'D:\KB\tools\gemini-web2api\gemini-auth.json'
d=json.load(open(p,encoding='utf-8'))
for k in ['cookie','sapisid','xsrf_token','gemini_bl','auth_user']:
 v=d.get(k)
 print(k, 'present' if v is not None and str(v)!='' else 'missing')
