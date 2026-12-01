from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-gemini-timeout-name.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')
if 'import unicodedata' not in s:
    s=s.replace('import re\n','import re\nimport unicodedata\n',1)
if 'ALPHA_AI_TIMEOUT_SECONDS' not in s:
    marker='ALPHA_SYNC_LEAD_MS = max(10.0, min(float(os.getenv("ALPHA_MINI_SYNC_LEAD_MS", "35")), 1000.0))\n'
    repl=marker+'ALPHA_AI_TIMEOUT_SECONDS = max(45.0, min(float(os.getenv("ALPHA_MINI_AI_TIMEOUT_SECONDS", "90")), 180.0))\n'
    if marker not in s: raise SystemExit('timeout marker not found')
    s=s.replace(marker,repl,1)
old='''    normalized = re.sub(r"[^a-z0-9\\s]", " ", str(user_text or "").lower())\n    normalized = re.sub(r"\\s+", " ", normalized).strip()\n'''
new='''    raw_text = str(user_text or "").lower()\n    ascii_text = "".join(\n        ch for ch in unicodedata.normalize("NFD", raw_text)\n        if unicodedata.category(ch) != "Mn"\n    )\n    normalized = re.sub(r"[^a-z0-9\\s]", " ", ascii_text)\n    normalized = re.sub(r"\\s+", " ", normalized).strip()\n'''
if old in s:
    s=s.replace(old,new,1)
if 'assistant_name' not in s:
    marker='''    if normalized in origin_queries or normalized.startswith(origin_prefixes):\n        return {\n            "reply": "I'm from AIBOT DNTU.",\n            # Speak the answer deterministically and spell DNTU letter-by-letter.\n            "tts_text": "I'm from A I Bot, D N T U.",\n            "intent": "assistant_origin",\n        }\n    return None\n'''
    repl='''    if normalized in origin_queries or normalized.startswith(origin_prefixes):\n        return {\n            "reply": "I'm from AIBOT DNTU.",\n            # Speak the answer deterministically and spell DNTU letter-by-letter.\n            "tts_text": "I'm from A I Bot, D N T U.",\n            "intent": "assistant_origin",\n        }\n    name_queries = {\n        "what is your name",\n        "whats your name",\n        "who are you",\n        "tell me your name",\n        "ban ten gi",\n        "ten ban la gi",\n        "ban la ai",\n    }\n    if normalized in name_queries:\n        if normalized in {"ban ten gi", "ten ban la gi", "ban la ai"}:\n            return {"reply": "Mình là Mini.", "tts_text": "Mình là Mini.", "intent": "assistant_name"}\n        return {"reply": "I'm Mini.", "tts_text": "I'm Mini.", "intent": "assistant_name"}\n    return None\n'''
    if marker not in s: raise SystemExit('builtin marker not found')
    s=s.replace(marker,repl,1)
s=s.replace('with urlopen(request, timeout=45) as response:','with urlopen(request, timeout=ALPHA_AI_TIMEOUT_SECONDS) as response:',1)
p.write_text(s,encoding='utf-8')
print('PATCHED')
print('BACKUP',bak)
