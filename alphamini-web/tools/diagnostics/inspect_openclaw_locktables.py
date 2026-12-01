import sqlite3, os
p=os.path.join(os.environ['USERPROFILE'],'.openclaw','state','openclaw.sqlite')
c=sqlite3.connect('file:'+p+'?mode=ro', uri=True)
q="""select name from sqlite_master where type='table' and (name like '%lock%' or name like '%lease%' or name like '%coord%' or name like '%owner%' or name like '%maintenance%' or name like '%migration%') order by name"""
print([r[0] for r in c.execute(q)])
