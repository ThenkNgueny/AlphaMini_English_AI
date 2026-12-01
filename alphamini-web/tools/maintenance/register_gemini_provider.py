import sqlite3,os,json,uuid,datetime
p=os.path.join(os.environ['APPDATA'],'9router','db','data.sqlite')
c=sqlite3.connect(p,timeout=15)
try:
 c.execute('BEGIN IMMEDIATE')
 found=c.execute("select id from providerNodes where name=?",('Gemini Web',)).fetchone()
 if found: node=found[0]; print('Node already exists')
 else:
  node='openai-compatible-chat-'+str(uuid.uuid4())
  now=datetime.datetime.now(datetime.timezone.utc).isoformat()
  d={'prefix':'gw','apiType':'chat','baseUrl':'http://127.0.0.1:8081/v1'}
  c.execute('insert into providerNodes(id,type,name,data,createdAt,updatedAt) values(?,?,?,?,?,?)',(node,'openai-compatible','Gemini Web',json.dumps(d),now,now))
  print('Gemini Web provider node created')
 existing=c.execute('select id from providerConnections where provider=? and name=?',(node,'Gemini Web Local')).fetchone()
 if not existing:
  now=datetime.datetime.now(datetime.timezone.utc).isoformat()
  data={'defaultModel':'gemini-3.6-flash','apiKey':'sk-gemini','testStatus':'untested','providerSpecificData':{'prefix':'gw','apiType':'chat','baseUrl':'http://127.0.0.1:8081/v1','nodeName':'Gemini Web','connectionProxyEnabled':False,'connectionProxyUrl':'','connectionNoProxy':True}}
  c.execute('insert into providerConnections(id,provider,authType,name,email,priority,isActive,data,createdAt,updatedAt) values(?,?,?,?,?,?,?,?,?,?)',(str(uuid.uuid4()),node,'apikey','Gemini Web Local',None,0,1,json.dumps(data),now,now))
  print('Gemini Web Local connection created')
 c.commit()
 print('Verified:',c.execute('select count(*) from providerNodes where name=?',('Gemini Web',)).fetchone()[0],c.execute('select count(*) from providerConnections where provider=?',(node,)).fetchone()[0])
except:
 c.rollback(); raise
finally: c.close()
