from pathlib import Path
import shutil, json, re, time
root=Path(r'D:\KB\english-robot-rag\alphamini-web')
p=root/'backend'/'bridge.py'
bak=p.with_name('bridge.pre-wake-self-echo-guard.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')

# Configurable acknowledgement settle delay. wakeup_2 contains spoken "I'm here".
old='''    "wake_ack_audio": "wakeup_2",\n    "wake_ack_fallback_audio": "wakeup_1",\n'''
new='''    "wake_ack_audio": "wakeup_2",\n    "wake_ack_fallback_audio": "wakeup_1",\n    "wake_ack_settle_ms": 1200,\n'''
if old not in s: raise SystemExit('wake ack defaults marker missing')
s=s.replace(old,new,1)

# Config snapshot.
old='''            "wake_ack_audio": str(_assistant_config.get("wake_ack_audio") or "wakeup_2"),\n            "wake_ack_fallback_audio": str(_assistant_config.get("wake_ack_fallback_audio") or "wakeup_1"),\n'''
new='''            "wake_ack_audio": str(_assistant_config.get("wake_ack_audio") or "wakeup_2"),\n            "wake_ack_fallback_audio": str(_assistant_config.get("wake_ack_fallback_audio") or "wakeup_1"),\n            "wake_ack_settle_ms": int(_assistant_config.get("wake_ack_settle_ms") or 1200),\n'''
if old not in s: raise SystemExit('wake ack snapshot marker missing')
s=s.replace(old,new,1)

# Make local wake acknowledgement wait long enough before opening command recording.
old='''    with _assistant_config_lock:\n        primary_audio = str(_assistant_config.get("wake_ack_audio") or "wakeup_2").strip()[:120]\n        fallback_audio = str(_assistant_config.get("wake_ack_fallback_audio") or "wakeup_1").strip()[:120]\n'''
new='''    with _assistant_config_lock:\n        primary_audio = str(_assistant_config.get("wake_ack_audio") or "wakeup_2").strip()[:120]\n        fallback_audio = str(_assistant_config.get("wake_ack_fallback_audio") or "wakeup_1").strip()[:120]\n        settle_ms = max(400, min(int(_assistant_config.get("wake_ack_settle_ms") or 1200), 3000))\n    settle_seconds = settle_ms / 1000.0\n'''
if old not in s: raise SystemExit('wake ack config block missing')
s=s.replace(old,new,1)
s=s.replace('''            # Give the earcon a brief head start before opening command ASR so\n            # Mini does not immediately capture its own acknowledgement.\n            return not stop_event.wait(0.35)\n''','''            # PRESET_LOCAL is fire-and-forget. wakeup_2 contains spoken audio\n            # ("I'm here"), so wait for the acknowledgement to finish and for\n            # the speaker/microphone acoustic tail to decay before recording.\n            return not stop_event.wait(settle_seconds)\n''',1)
s=s.replace('''        if bool(result.get("ok") or result.get("sent")):\n            return not stop_event.wait(0.35)\n''','''        if bool(result.get("ok") or result.get("sent")):\n            return not stop_event.wait(settle_seconds)\n''',1)

# Strip only the known wake acknowledgement echo while preserving the user's command.
marker='''def _assistant_low_quality_asr_reason(text: str) -> str:\n'''
if 'def _assistant_strip_wake_ack_echo(' not in s:
    helper=r'''def _assistant_strip_wake_ack_echo(text: str) -> tuple[str, str]:
    """Remove Mini's own wake acknowledgement from the start of ASR text.

    Example: "I'm here! Dance for me." -> "Dance for me.". The filter is
    intentionally prefix-only so a user asking about the phrase later is not
    modified.
    """
    value = str(text or "").strip()
    if not value:
        return "", ""
    patterns = (
        r"^\s*i\s*['’]?m\s+here\b[\s,!.?:;\-–—]*",
        r"^\s*i\s+am\s+here\b[\s,!.?:;\-–—]*",
    )
    for pattern in patterns:
        match = re.match(pattern, value, flags=re.IGNORECASE)
        if match:
            cleaned = value[match.end():].strip()
            return cleaned, value[:match.end()].strip()
    return value, ""


'''
    if marker not in s: raise SystemExit('low quality marker missing')
    s=s.replace(marker,helper+marker,1)

# Apply echo stripping immediately after command ASR, before continuation/history.
old='''            command = str(command or "").strip()\n            log.info("Assistant command ASR robot=%s text=%r", robot_id, command)\n            if command and not stop_event.is_set():\n'''
new='''            command = str(command or "").strip()\n            raw_command = command\n            command, stripped_echo = _assistant_strip_wake_ack_echo(command)\n            if stripped_echo:\n                log.warning(\n                    "Stripped wake acknowledgement echo robot=%s echo=%r raw=%r cleaned=%r",\n                    robot_id, stripped_echo, raw_command, command,\n                )\n            log.info("Assistant command ASR robot=%s text=%r", robot_id, command)\n            if command and not stop_event.is_set():\n'''
if old not in s: raise SystemExit('command ASR log marker missing')
s=s.replace(old,new,1)

p.write_text(s,encoding='utf-8',newline='\n')

# Persist setting.
cfg=root/'config'/'assistant.json'
d=json.loads(cfg.read_text(encoding='utf-8-sig'))
d['wake_ack_settle_ms']=1200
cfg.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')

# Remove cached bad self-echo prompts while preserving unrelated cache entries.
cache=root/'runtime'/'assistant_reply_cache.json'
if cache.exists():
    try: data=json.loads(cache.read_text(encoding='utf-8-sig') or '{}')
    except Exception: data={}
    if isinstance(data,dict):
        removed=[]
        for key in list(data):
            norm=re.sub(r'[^a-z0-9 ]+',' ',str(key).lower().replace("'",' '))
            norm=re.sub(r'\s+',' ',norm).strip()
            if norm.startswith('i m here') or norm.startswith('i am here'):
                removed.append(key); data.pop(key,None)
        cache.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
        print('CACHE_REMOVED',removed)

print('PATCHED',p)
print('BACKUP',bak)
print('wake_ack_settle_ms',d['wake_ack_settle_ms'])
