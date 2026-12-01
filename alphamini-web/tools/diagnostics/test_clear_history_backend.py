import sys
sys.path.insert(0,r'D:\KB\english-robot-rag\alphamini-web\backend')
import bridge
rid='test-clear-history'
s=bridge._assistant_session(rid)
s.update({'running':False,'phase':'waiting_wake','turn_count':7,'history':[{'role':'user','content':'hello'},{'role':'assistant','content':'hi'}],'last_heard':'hello mini','last_user_text':'hello','last_reply':'hi','last_response_id':'abc'})
out=bridge._assistant_clear_history(rid)
raw=bridge._assistant_session(rid)
print({'turn_count':raw['turn_count'],'history':raw['history'],'last_user_text':raw['last_user_text'],'last_reply':raw['last_reply'],'last_response_id':raw.get('last_response_id'),'phase':raw['phase']})
assert raw['turn_count']==0 and raw['history']==[] and raw['phase']=='waiting_wake'
print('CLEAR_HISTORY_UNIT_OK')
