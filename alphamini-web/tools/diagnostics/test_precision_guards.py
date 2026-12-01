import sys,json
sys.path.insert(0,r'D:\KB\english-robot-rag\alphamini-web\backend')
import bridge
samples=['Yeah! Where are you from?','Do you know?','Do you know','Tell me about','What time is it?','B','Dance for me.','Do you know Dong Nai City?']
for s in samples:
 print(json.dumps({'text':s,'continuation':bridge._assistant_command_needs_continuation(s),'quality':bridge._assistant_low_quality_asr_reason(s),'pathological':bridge._assistant_pathological_asr_reason(s)},ensure_ascii=False))
