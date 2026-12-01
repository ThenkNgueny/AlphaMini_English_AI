from pathlib import Path
import json, shutil
# Make the voice bridge fail fast enough for conversation but not before typical Gemini Web TTFT.
cfg=Path(r'D:\KB\tools\gemini-web2api\config-alphamini.json')
d=json.loads(cfg.read_text(encoding='utf-8-sig'))
d['retry_attempts']=1
d['retry_delay_sec']=0.2
d['request_timeout_sec']=60
d['temporary_chats']=True
cfg.write_text(json.dumps(d,indent=2),encoding='utf-8')

p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-fast-intents.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')
marker='''    if normalized in name_queries:\n        if normalized in {"ban ten gi", "ten ban la gi", "ban la ai"}:\n            return {"reply": "Mình là Mini.", "tts_text": "Mình là Mini.", "intent": "assistant_name"}\n        return {"reply": "I'm Mini.", "tts_text": "I'm Mini.", "intent": "assistant_name"}\n    return None\n'''
replacement='''    if normalized in name_queries:\n        if normalized in {"ban ten gi", "ten ban la gi", "ban la ai"}:\n            return {"reply": "Mình là Mini.", "tts_text": "Mình là Mini.", "intent": "assistant_name"}\n        return {"reply": "I'm Mini.", "tts_text": "I'm Mini.", "intent": "assistant_name"}\n\n    if normalized in {"hello", "hi", "hey", "hello mini", "hi mini", "xin chao", "chao mini"}:\n        if normalized in {"xin chao", "chao mini"}:\n            return {"reply": "Xin chào! Mình là Mini.", "tts_text": "Xin chào! Mình là Mini.", "intent": "assistant_greeting"}\n        return {"reply": "Hello! I'm Mini.", "tts_text": "Hello! I'm Mini.", "intent": "assistant_greeting"}\n    if normalized in {"how are you", "how are you doing", "ban khoe khong", "ban the nao"}:\n        if normalized in {"ban khoe khong", "ban the nao"}:\n            return {"reply": "Mình khỏe, cảm ơn bạn!", "tts_text": "Mình khỏe, cảm ơn bạn!", "intent": "assistant_smalltalk"}\n        return {"reply": "I'm doing great, thank you!", "tts_text": "I'm doing great, thank you!", "intent": "assistant_smalltalk"}\n    if normalized in {"thank you", "thanks", "thank you mini", "cam on", "cam on ban", "cam on mini"}:\n        if normalized.startswith("cam on"):\n            return {"reply": "Không có gì!", "tts_text": "Không có gì!", "intent": "assistant_thanks"}\n        return {"reply": "You're welcome!", "tts_text": "You're welcome!", "intent": "assistant_thanks"}\n    if normalized in {"bye", "goodbye", "bye mini", "tam biet", "tam biet mini"}:\n        if normalized.startswith("tam biet"):\n            return {"reply": "Tạm biệt!", "tts_text": "Tạm biệt!", "intent": "assistant_goodbye"}\n        return {"reply": "Goodbye!", "tts_text": "Goodbye!", "intent": "assistant_goodbye"}\n    if normalized in {"what can you do", "what do you do", "ban lam duoc gi", "ban co the lam gi"}:\n        if normalized in {"ban lam duoc gi", "ban co the lam gi"}:\n            return {"reply": "Mình có thể nghe và trả lời câu hỏi của bạn.", "tts_text": "Mình có thể nghe và trả lời câu hỏi của bạn.", "intent": "assistant_capabilities"}\n        return {"reply": "I can listen and answer your questions.", "tts_text": "I can listen and answer your questions.", "intent": "assistant_capabilities"}\n    return None\n'''
if marker not in s: raise SystemExit('fast intent insertion marker not found')
s=s.replace(marker,replacement,1)
p.write_text(s,encoding='utf-8')
print('BRIDGE_CFG', {k:d.get(k) for k in ['retry_attempts','request_timeout_sec','temporary_chats']})
print('ALPHAMINI_FAST_INTENTS_PATCHED')
print('BACKUP',bak)
