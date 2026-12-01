import json,os,shutil
p=os.path.join(os.environ['USERPROFILE'],'.openclaw','openclaw.json')
backup=p+'.pre-gemini-speed-agent.bak'
shutil.copy2(p,backup)
ws=os.path.join(os.environ['USERPROFILE'],'.openclaw','workspace-gemini-speed')
os.makedirs(ws,exist_ok=True)
j=json.load(open(p,encoding='utf-8-sig'))
entries=j['agents']['entries']
agent={
  'model':'gemwebdirect/gemini-3.6-flash',
  'models':{'gemwebdirect/gemini-3.6-flash':{'agentRuntime':{'id':'openclaw'}}},
  'workspace':ws,
  'tools':{'deny':['*']},
  'skills':[]
}
if isinstance(entries,dict): entries['gemini-speed']=agent
else:
  agent['id']='gemini-speed'; entries.append(agent)
with open(p,'w',encoding='utf-8') as f: json.dump(j,f,ensure_ascii=False,indent=2)
print('BACKUP',backup)
print('WORKSPACE',ws)
print('AGENT',agent)
