from pathlib import Path
import shutil, json
root=Path(r'D:\KB\english-robot-rag\alphamini-web')
p=root/'backend'/'bridge.py'
bak=p.with_name('bridge.pre-wake-ack-wakeup2.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')

# Add configurable wake acknowledgement sounds.
old='''    "wake_word": "hello mini",\n'''
new='''    "wake_word": "hello mini",\n    "wake_ack_audio": "wakeup_2",\n    "wake_ack_fallback_audio": "wakeup_1",\n'''
if '"wake_ack_audio": "wakeup_2"' not in s:
    if old not in s: raise SystemExit('wake default marker missing')
    s=s.replace(old,new,1)

# Surface values in config snapshot.
needle='''            "wake_word": str(_assistant_config.get("wake_word") or "hello mini"),\n            "wake_mode": str(_assistant_config.get("wake_mode") or "strict_phrase"),\n'''
repl='''            "wake_word": str(_assistant_config.get("wake_word") or "hello mini"),\n            "wake_ack_audio": str(_assistant_config.get("wake_ack_audio") or "wakeup_2"),\n            "wake_ack_fallback_audio": str(_assistant_config.get("wake_ack_fallback_audio") or "wakeup_1"),\n            "wake_mode": str(_assistant_config.get("wake_mode") or "strict_phrase"),\n'''
if needle not in s: raise SystemExit('config snapshot marker missing')
s=s.replace(needle,repl,1)

# Use configured primary/fallback instead of hard-coded wakeup_1/wakeup_2.
start=s.index('def _assistant_play_wake_ack(')
end=s.index('\n\ndef _assistant_start_random_dance',start)
block=s[start:end]
old_block=block
block=block.replace('''    try:\n        result = worker_request_at(\n            slot["base_url"],\n            "/api/audio/play-local",\n            method="POST",\n            payload={"audio_name": "wakeup_1", "volume": 1.0},\n''','''    with _assistant_config_lock:\n        primary_audio = str(_assistant_config.get("wake_ack_audio") or "wakeup_2").strip()[:120]\n        fallback_audio = str(_assistant_config.get("wake_ack_fallback_audio") or "wakeup_1").strip()[:120]\n    try:\n        result = worker_request_at(\n            slot["base_url"],\n            "/api/audio/play-local",\n            method="POST",\n            payload={"audio_name": primary_audio, "volume": 1.0},\n''',1)
block=block.replace('''    # The connected Alpha Mini exposes wakeup_1 / wakeup_2 in its PRESET_LOCAL\n    # catalog. If the primary sound fails, try the second built-in wake sound\n    # before falling back to TTS.\n    try:\n''','''    # Try the configured fallback before falling back to TTS.\n    try:\n''',1)
block=block.replace('''            payload={"audio_name": "wakeup_2", "volume": 1.0},\n''','''            payload={"audio_name": fallback_audio, "volume": 1.0},\n''',1)
if block==old_block: raise SystemExit('wake ack block was not patched')
s=s[:start]+block+s[end:]
p.write_text(s,encoding='utf-8',newline='\n')

cfg=root/'config'/'assistant.json'
d=json.loads(cfg.read_text(encoding='utf-8-sig'))
d['wake_ack_audio']='wakeup_2'
d['wake_ack_fallback_audio']='wakeup_1'
cfg.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')
print('PATCHED',p)
print('BACKUP',bak)
print('wake_ack_audio=',d['wake_ack_audio'])
print('fallback=',d['wake_ack_fallback_audio'])
