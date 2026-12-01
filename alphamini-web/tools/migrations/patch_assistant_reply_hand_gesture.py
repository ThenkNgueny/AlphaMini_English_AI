from pathlib import Path
import shutil, json
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-reply-hand-gesture.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')

# Defaults: enabled on every AI reply, using the robot's real built-in wave action.
old='''    "command_window_ms": 8000,\n    "max_reply_chars": 700,\n'''
new='''    "command_window_ms": 8000,\n    "reply_gesture_enabled": True,\n    "reply_gesture_action": "say_hello_avatar",\n    "max_reply_chars": 700,\n'''
if old not in s: raise SystemExit('assistant defaults marker missing')
s=s.replace(old,new,1)

# Add best-effort gesture helper before the TTS timing helper.
marker='''def _assistant_tts_wait_seconds(text: str) -> float:\n'''
if 'def _assistant_start_reply_gesture(' not in s:
    helper=r'''def _assistant_start_reply_gesture(slot: dict[str, Any]) -> bool:
    """Queue a short hand gesture in parallel with an assistant reply.

    The assistant gesture is deliberately skipped when an operator action is
    already running or queued, so conversational animation never interferes
    with the explicit fleet/action queue.
    """
    with _assistant_config_lock:
        enabled = bool(_assistant_config.get("reply_gesture_enabled", True))
        action_name = str(
            _assistant_config.get("reply_gesture_action") or "say_hello_avatar"
        ).strip()[:160]
    if not enabled or not action_name:
        return False
    try:
        metrics = worker_request_at(slot["base_url"], "/api/metrics", timeout=1.5)
        action_queue = metrics.get("action_queue") or {}
        total_actions = int(action_queue.get("total_count") or 0)
        current_command = metrics.get("current_command") or {}
        if total_actions > 0 or str(current_command.get("name") or "") in {"move", "action"}:
            log.info(
                "Assistant reply gesture skipped worker=%s action=%s busy_actions=%s current=%s",
                slot.get("port"), action_name, total_actions, current_command.get("name"),
            )
            return False
        queued = worker_request_at(
            slot["base_url"],
            "/api/action",
            method="POST",
            payload={"action_name": action_name},
            timeout=3.0,
        )
        ok = bool(queued.get("queued"))
        log.info(
            "Assistant reply gesture worker=%s action=%s queued=%s sequence=%s",
            slot.get("port"), action_name, ok, queued.get("sequence"),
        )
        return ok
    except Exception as exc:
        # Gesture failure must never prevent the spoken answer.
        log.warning("Assistant reply gesture failed worker=%s: %s", slot.get("port"), exc)
        return False


'''
    if marker not in s: raise SystemExit('tts timing marker missing')
    s=s.replace(marker,helper+marker,1)

# Start the gesture just before reliable TTS.
old='''            _assistant_update(robot_id, phase="speaking", last_reply=reply, last_error=None)\n            try:\n                tts_job = worker_request_at(slot["base_url"], "/api/tts", method="POST", payload={"text": tts_reply, "reliable": True}, timeout=8)\n'''
new='''            _assistant_update(robot_id, phase="speaking", last_reply=reply, last_error=None)\n            gesture_started = _assistant_start_reply_gesture(slot)\n            # Let the action startup reach the robot before TTS. Some firmware\n            # resets audio when a body action first starts; this tiny lead avoids\n            # clipping the beginning of Mini's spoken reply while still making\n            # motion and speech feel simultaneous.\n            if gesture_started and stop_event.wait(0.18):\n                break\n            try:\n                tts_job = worker_request_at(slot["base_url"], "/api/tts", method="POST", payload={"text": tts_reply, "reliable": True}, timeout=8)\n'''
if old not in s: raise SystemExit('speaking/TTS block missing')
s=s.replace(old,new,1)

p.write_text(s,encoding='utf-8',newline='\n')

cfg=Path(r'D:\KB\english-robot-rag\alphamini-web\config\assistant.json')
d=json.loads(cfg.read_text(encoding='utf-8-sig'))
d['reply_gesture_enabled']=True
d['reply_gesture_action']='say_hello_avatar'
cfg.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')
print('PATCHED',p)
print('BACKUP',bak)
print('CONFIG gesture=',d['reply_gesture_enabled'],d['reply_gesture_action'])
