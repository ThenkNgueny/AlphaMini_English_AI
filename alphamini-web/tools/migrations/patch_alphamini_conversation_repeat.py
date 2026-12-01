from pathlib import Path
import shutil, json, time
b=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=b.with_name('bridge.pre-conversation-repeat-fix.py')
if not bak.exists(): shutil.copy2(b,bak)
s=b.read_text(encoding='utf-8-sig')

# Strengthen the default prompt against persona echoing.
old='''        "Your name is Mini. If the user asks where you are from (including ASR variants such as 'where are you form'), "\n        "answer exactly: I'm from AIBOT DNTU. Answer in the same language as the user unless they explicitly request another language. "\n        "Prefer one to three short, natural sentences that are easy for the robot to speak aloud. Do not use markdown, headings, bullet lists, "\n'''
new='''        "Your name is Mini. If the user asks where you are from (including ASR variants such as 'where are you form'), "\n        "answer exactly: I'm from AIBOT DNTU. Answer in the same language as the user unless they explicitly request another language. "\n        "Answer the user's current question directly. Do not introduce yourself, repeat your identity, or mention AIBOT DNTU unless the user specifically asks about your name, identity, origin, or location. "\n        "If the user's request is incomplete or ambiguous, ask one short clarification question instead of guessing. "\n        "Prefer one to three short, natural sentences that are easy for the robot to speak aloud. Do not use markdown, headings, bullet lists, "\n'''
if old not in s: raise SystemExit('default prompt marker missing')
s=s.replace(old,new,1)

# Never cache ASR fragments / incomplete questions.
needle='''def _assistant_cacheable(user_text: str) -> bool:\n    key = _assistant_cache_key(user_text)\n    if len(key) < 4 or len(key) > 160:\n        return False\n'''
repl='''def _assistant_cacheable(user_text: str) -> bool:\n    key = _assistant_cache_key(user_text)\n    if len(key) < 4 or len(key) > 160:\n        return False\n    incomplete = {\n        "do you know", "do you know about", "do you know where", "do you know who", "do you know what",\n        "can you tell", "can you tell me", "can you tell me about", "can you say",\n        "what is", "what s", "who is", "where is", "when is", "why is",\n        "tell me about", "have you heard of", "what do you know about",\n    }\n    if key in incomplete:\n        return False\n'''
if needle not in s: raise SystemExit('cacheable marker missing')
s=s.replace(needle,repl,1)

# Catch apostrophe-normalized name variants and incomplete ASR fragments locally.
needle='''    name_queries = {\n        "what is your name",\n        "whats your name",\n        "who are you",\n        "tell me your name",\n'''
repl='''    name_queries = {\n        "what is your name",\n        "whats your name",\n        "what s your name",\n        "what is the name",\n        "whats the name",\n        "what s the name",\n        "what is your robot name",\n        "what s your robot name",\n        "who are you",\n        "tell me your name",\n'''
if needle not in s: raise SystemExit('name queries marker missing')
s=s.replace(needle,repl,1)

needle='''    if normalized in name_queries:\n        if normalized in {"ban ten gi", "ten ban la gi", "ban la ai"}:\n            return {"reply": "Mình là Mini.", "tts_text": "Mình là Mini.", "intent": "assistant_name"}\n        return {"reply": "I'm Mini.", "tts_text": "I'm Mini.", "intent": "assistant_name"}\n\n    if normalized in {"hello", "hi", "hey", "hello mini", "hi mini", "xin chao", "chao mini"}:\n'''
repl='''    if normalized in name_queries:\n        if normalized in {"ban ten gi", "ten ban la gi", "ban la ai"}:\n            return {"reply": "Mình là Mini.", "tts_text": "Mình là Mini.", "intent": "assistant_name"}\n        return {"reply": "I'm Mini.", "tts_text": "I'm Mini.", "intent": "assistant_name"}\n\n    # If Alpha Mini ASR finalizes an incomplete clause and the continuation\n    # window is silent, ask for the missing object instead of sending a vague\n    # fragment to the model, where persona text can dominate the reply.\n    clarification_replies = {\n        "do you know": "What would you like to know?",\n        "do you know about": "What would you like to know about?",\n        "can you tell": "What would you like me to tell you?",\n        "can you tell me": "What would you like me to tell you?",\n        "can you say": "What would you like me to say?",\n        "what is": "What would you like to ask about?",\n        "what s": "What would you like to ask about?",\n        "tell me about": "What would you like me to tell you about?",\n    }\n    if normalized in clarification_replies:\n        reply = clarification_replies[normalized]\n        return {"reply": reply, "tts_text": reply, "intent": "assistant_clarification"}\n\n    if normalized in {"hello", "hi", "hey", "hello mini", "hi mini", "xin chao", "chao mini"}:\n'''
if needle not in s: raise SystemExit('builtin insertion marker missing')
s=s.replace(needle,repl,1)

# Log cache hits so future repeats are diagnosable without logging secrets.
needle='''    cached_reply = _assistant_cache_get(user_text)\n    if cached_reply:\n        return cached_reply, {"response_id": None, "model": model, "provider": "cache", "provider_label": "Local reply cache"}\n'''
repl='''    cached_reply = _assistant_cache_get(user_text)\n    if cached_reply:\n        log.info("Assistant cache hit key=%r", _assistant_cache_key(user_text))\n        return cached_reply, {"response_id": None, "model": model, "provider": "cache", "provider_label": "Local reply cache"}\n'''
if needle not in s: raise SystemExit('cache hit marker missing')
s=s.replace(needle,repl,1)

b.write_text(s,encoding='utf-8')

# Update the live persisted system prompt without touching protected provider keys.
cfg=Path(r'D:\KB\english-robot-rag\alphamini-web\config\assistant.json')
data=json.loads(cfg.read_text(encoding='utf-8-sig'))
prompt=str(data.get('system_prompt') or '')
extra=(" Answer the user's current question directly. Do not introduce yourself, repeat your identity, or mention AIBOT DNTU unless the user specifically asks about your name, identity, origin, or location. If the user's request is incomplete or ambiguous, ask one short clarification question instead of guessing.")
if "Do not introduce yourself, repeat your identity" not in prompt:
    data['system_prompt']=(prompt.rstrip()+extra).strip()
    cfg.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')

# Invalidate bad/stale response cache, preserving a backup for inspection.
cache=Path(r'D:\KB\english-robot-rag\alphamini-web\runtime\assistant_reply_cache.json')
if cache.exists():
    cbak=cache.with_name(f'assistant_reply_cache.pre-repeat-fix-{int(time.time())}.json')
    shutil.copy2(cache,cbak)
cache.parent.mkdir(parents=True,exist_ok=True)
cache.write_text('{}\n',encoding='utf-8')

print('PATCHED',b)
print('BACKUP',bak)
print('CACHE_CLEARED',cache)
print('CONFIG_PROMPT_UPDATED',cfg)
