import sqlite3,os,json,datetime
p=os.path.join(os.environ['APPDATA'],'9router','db','data.sqlite')
bak=os.path.join(os.environ['APPDATA'],'9router','db','data.pre-gemweb.sqlite')
src=sqlite3.connect(p); dst=sqlite3.connect(bak); src.backup(dst); dst.close()
try:
    src.execute('BEGIN IMMEDIATE')
    row=src.execute("select id,data from providerNodes where name='Gemini Web'").fetchone()
    if not row: raise SystemExit('Gemini Web provider node not found')
    node_id,data=row; d=json.loads(data or '{}'); d['prefix']='gemweb'; d['apiType']='chat'; d['baseUrl']='http://127.0.0.1:8081/v1'
    src.execute('update providerNodes set data=?, updatedAt=? where id=?',(json.dumps(d,separators=(',',':')),datetime.datetime.now(datetime.timezone.utc).isoformat(),node_id))
    rows=src.execute('select id,data from providerConnections where provider=?',(node_id,)).fetchall()
    for cid,cdata in rows:
        cd=json.loads(cdata or '{}'); ps=cd.get('providerSpecificData') or {}; ps['prefix']='gemweb'; ps['apiType']='chat'; ps['baseUrl']='http://127.0.0.1:8081/v1'; cd['providerSpecificData']=ps; cd['defaultModel']='gemini-3.6-flash'
        src.execute('update providerConnections set data=?, updatedAt=? where id=?',(json.dumps(cd,separators=(',',':')),datetime.datetime.now(datetime.timezone.utc).isoformat(),cid))
    src.commit()
    print('UPDATED_NODE',node_id)
    print('PREFIX',json.loads(src.execute('select data from providerNodes where id=?',(node_id,)).fetchone()[0]).get('prefix'))
    print('CONNECTIONS',len(rows))
    print('BACKUP',bak)
except:
    src.rollback(); raise
finally:
    src.close()
