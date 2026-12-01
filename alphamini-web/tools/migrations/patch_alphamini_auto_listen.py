from pathlib import Path
import json, shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-auto-listen.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')

# Default + load/save/snapshot support.
needle='''    "wake_mode": "strict_phrase",\n    "wake_window_ms": 8000,\n'''
repl='''    "wake_mode": "strict_phrase",\n    "auto_listen": True,\n    "wake_window_ms": 8000,\n'''
if needle not in s: raise SystemExit('assistant defaults marker not found')
s=s.replace(needle,repl,1)

old='''        for key in ("provider", "wake_word", "wake_mode", "wake_window_ms", "command_window_ms", "max_reply_chars", "system_prompt"):\n'''
new='''        for key in ("provider", "wake_word", "wake_mode", "auto_listen", "wake_window_ms", "command_window_ms", "max_reply_chars", "system_prompt"):\n'''
if old not in s: raise SystemExit('load keys marker not found')
s=s.replace(old,new,1)

needle='''            "wake_mode": str(_assistant_config.get("wake_mode") or "strict_phrase"),\n            "wake_window_ms": int(_assistant_config.get("wake_window_ms") or 1200),\n'''
repl='''            "wake_mode": str(_assistant_config.get("wake_mode") or "strict_phrase"),\n            "auto_listen": bool(_assistant_config.get("auto_listen", True)),\n            "wake_window_ms": int(_assistant_config.get("wake_window_ms") or 1200),\n'''
if needle not in s: raise SystemExit('snapshot marker not found')
s=s.replace(needle,repl,1)

needle='''        if "wake_mode" in data:\n            wake_mode = str(data.get("wake_mode") or "").strip().lower()\n            if wake_mode not in {"native_or_phrase", "strict_phrase"}:\n                raise ValueError("wake_mode khA\u0027ng h\u00A0\u00AF\u0153p l\u00A0\u00AF\u00D8")\n            _assistant_config["wake_mode"] = wake_mode\n'''
# Encoding in literal error can differ; insert based on next stable line instead.
if '        if "auto_listen" in data:' not in s:
    anchor='''            _assistant_config["wake_mode"] = wake_mode\n'''
    if anchor not in s: raise SystemExit('wake_mode assignment marker not found')
    s=s.replace(anchor,anchor+'''        if "auto_listen" in data:\n            _assistant_config["auto_listen"] = bool(data.get("auto_listen"))\n''',1)

# Helper to persist listening intent and auto-start after connection recovery.
marker='def _assistant_start(robot_id: str) -> dict[str, Any]:\n'
if 'def _set_auto_listen' not in s:
    helper=r'''def _set_auto_listen(enabled: bool) -> None:
    with _assistant_config_lock:
        _assistant_config["auto_listen"] = bool(enabled)
        _save_assistant_config()


def _maybe_auto_start_assistant(robot_id: str) -> None:
    with _assistant_config_lock:
        enabled = bool(_assistant_config.get("auto_listen", True))
    if not enabled:
        return
    with _assistant_sessions_lock:
        thread = _assistant_threads.get(robot_id)
        if thread and thread.is_alive():
            return
    try:
        status = _assistant_start(robot_id)
        log.info(
            "Assistant auto-resumed robot=%s phase=%s running=%s",
            robot_id, status.get("phase"), status.get("running"),
        )
    except Exception as exc:
        log.info("Assistant auto-resume deferred robot=%s: %s", robot_id, exc)


'''
    if marker not in s: raise SystemExit('assistant_start marker not found')
    s=s.replace(marker,helper+marker,1)

# Successful connect schedules auto-resume asynchronously after state has settled.
needle='''        log.info("Robot connected address=%s worker=%s", address, slot.get("port") if slot else "?")\n'''
repl='''        log.info("Robot connected address=%s worker=%s", address, slot.get("port") if slot else "?")\n        threading.Thread(\n            target=lambda: (time.sleep(0.25), _maybe_auto_start_assistant(rid)),\n            name=f"alpha-auto-listen-{rid[:8]}",\n            daemon=True,\n        ).start()\n'''
if needle not in s: raise SystemExit('connect success log marker not found')
s=s.replace(needle,repl,1)

# Web Start/Stop update persistent user intent.
needle='''                try:\n                    return self._json(200, {"ok": True, "assistant": _assistant_start(rid)})\n'''
repl='''                try:\n                    _set_auto_listen(True)\n                    return self._json(200, {"ok": True, "assistant": _assistant_start(rid)})\n'''
if needle not in s: raise SystemExit('assistant start endpoint marker not found')
s=s.replace(needle,repl,1)

needle='''                try:\n                    return self._json(200, {"ok": True, "assistant": _assistant_stop(rid)})\n'''
repl='''                try:\n                    _set_auto_listen(False)\n                    return self._json(200, {"ok": True, "assistant": _assistant_stop(rid)})\n'''
if needle not in s: raise SystemExit('assistant stop endpoint marker not found')
s=s.replace(needle,repl,1)

p.write_text(s,encoding='utf-8')
print('PATCHED',p)
print('BACKUP',bak)

# Enable auto-listen for the current setup.
cfg=Path(r'D:\KB\english-robot-rag\alphamini-web\config\assistant.json')
d=json.loads(cfg.read_text(encoding='utf-8-sig'))
d['auto_listen']=True
cfg.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')
print('AUTO_LISTEN=',d['auto_listen'])
