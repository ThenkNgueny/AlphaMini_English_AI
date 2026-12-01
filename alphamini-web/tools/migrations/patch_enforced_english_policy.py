from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-enforced-english-policy.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')

# Hard language policy independent of editable UI system prompt.
anchor='ALPHA_MULTILINGUAL_ASR_ENABLED = os.getenv("ALPHA_MULTILINGUAL_ASR_ENABLED", "true").lower() == "true"\n'
if 'ASSISTANT_ENGLISH_ONLY_POLICY' not in s:
    policy='''ASSISTANT_ENGLISH_ONLY_POLICY = (\n    "LANGUAGE POLICY: Always answer in English, even if the user speaks Vietnamese or mixes languages. "\n    "Vietnamese text may appear in the input because speech recognition is multilingual. "\n    "Preserve Vietnamese proper nouns exactly as recognized, including diacritics when present. "\n    "Do not translate, anglicize, respell, or strip diacritics from Vietnamese names of people, places, schools, organizations, streets, or landmarks. "\n    "All explanatory words around those proper nouns must be English."\n)\n'''
    if anchor not in s: raise SystemExit('policy anchor missing')
    s=s.replace(anchor,anchor+policy,1)

# Vietnamese đ does not decompose under NFD; normalize it explicitly for local intents.
old='''    raw_text = str(user_text or "").lower()\n    ascii_text = "".join(\n'''
new='''    raw_text = str(user_text or "").lower().replace("đ", "d")\n    ascii_text = "".join(\n'''
if old not in s: raise SystemExit('builtin normalize marker missing')
s=s.replace(old,new,1)

# Append immutable language policy to whatever prompt is saved in the UI.
old='''        instructions = str(_assistant_config.get("system_prompt") or ASSISTANT_DEFAULTS["system_prompt"]).strip()\n        max_chars = max(80, min(int(_assistant_config.get("max_reply_chars") or 700), 950))\n'''
new='''        configured_instructions = str(_assistant_config.get("system_prompt") or ASSISTANT_DEFAULTS["system_prompt"]).strip()\n        instructions = configured_instructions + "\\n\\n" + ASSISTANT_ENGLISH_ONLY_POLICY\n        max_chars = max(80, min(int(_assistant_config.get("max_reply_chars") or 700), 950))\n'''
if old not in s: raise SystemExit('generate instructions marker missing')
s=s.replace(old,new,1)
p.write_text(s,encoding='utf-8',newline='\n')
print('ENGLISH_POLICY_ENFORCED')
print('BACKUP',bak)
