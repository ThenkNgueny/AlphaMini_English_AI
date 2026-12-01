from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-random-dance-voice-command.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')

# random is only used for the voice-command dance selector.
if 'import random\n' not in s:
    s=s.replace('import queue\n','import queue\nimport random\n',1)

# Known-good dance actions verified from this robot firmware. These names also
# map to PRESET_LOCAL companion music in the worker.
anchor='ASSISTANT_REPLY_CACHE_PATH = APP_ROOT / "runtime" / "assistant_reply_cache.json"\n'
if 'ASSISTANT_RANDOM_DANCE_ACTIONS' not in s:
    block='''ASSISTANT_RANDOM_DANCE_ACTIONS = (\n    "dance_0001en", "dance_0002en", "dance_0003en", "dance_0004en",\n    "dance_0005en", "dance_0006en", "dance_0007en", "dance_0008en",\n    "dance_0009en", "dance_0010en", "dance_0011en",\n)\n'''
    if anchor not in s: raise SystemExit('dance constant anchor missing')
    s=s.replace(anchor,anchor+block,1)

# Add English dance intent before generic small-talk handling.
marker='''    clarification_replies = {\n'''
if 'assistant_random_dance' not in s:
    dance_block='''    dance_queries = {\n        "dance for me",\n        "can you dance",\n        "could you dance",\n        "do a dance",\n        "do a dance for me",\n        "show me a dance",\n        "show me your dance",\n        "dance to a random song",\n        "dance to any song",\n        "play a dance",\n        "start dancing",\n        "lets dance",\n        "let s dance",\n    }\n    if normalized in dance_queries:\n        return {\n            "reply": "Sure! Let's dance.",\n            "tts_text": "Sure! Let's dance.",\n            "intent": "assistant_random_dance",\n        }\n\n'''
    if marker not in s: raise SystemExit('builtin dance insertion marker missing')
    s=s.replace(marker,dance_block+marker,1)

# Helpers: select a different dance when possible, enqueue, then wait until its
# serial action sequence is no longer running/pending before wake ASR resumes.
helper_marker='''def _assistant_start_reply_gesture(slot: dict[str, Any]) -> bool:\n'''
if 'def _assistant_start_random_dance(' not in s:
    helper=r'''def _assistant_start_random_dance(slot: dict[str, Any], robot_id: str) -> dict[str, Any]:
    with _assistant_sessions_lock:
        session = _assistant_session(robot_id)
        previous = str(session.get("last_dance_action") or "")
    choices = [name for name in ASSISTANT_RANDOM_DANCE_ACTIONS if name != previous]
    if not choices:
        choices = list(ASSISTANT_RANDOM_DANCE_ACTIONS)
    action_name = random.choice(choices)
    queued = worker_request_at(
        slot["base_url"],
        "/api/action",
        method="POST",
        payload={"action_name": action_name},
        timeout=4.0,
    )
    if bool(queued.get("queued")):
        with _assistant_sessions_lock:
            _assistant_session(robot_id)["last_dance_action"] = action_name
        log.info(
            "Assistant random dance robot=%s worker=%s action=%s sequence=%s",
            robot_id, slot.get("port"), action_name, queued.get("sequence"),
        )
    return {**queued, "action_name": action_name}


def _assistant_wait_for_action_completion(
    slot: dict[str, Any], sequence: int | None, stop_event: threading.Event, timeout: float = 45.0
) -> bool:
    if not sequence:
        return True
    deadline = time.monotonic() + max(5.0, timeout)
    while time.monotonic() < deadline and not stop_event.is_set():
        try:
            metrics = worker_request_at(slot["base_url"], "/api/metrics", timeout=2.0)
            aq = metrics.get("action_queue") or {}
            running = aq.get("running") or {}
            pending = aq.get("pending") or []
            active = int(running.get("sequence") or -1) == int(sequence)
            if not active:
                active = any(int(item.get("sequence") or -1) == int(sequence) for item in pending)
            if not active:
                return True
        except Exception:
            # Keep the action best-effort; connection supervision handles real loss.
            pass
        if stop_event.wait(0.25):
            return False
    return not stop_event.is_set()


'''
    if helper_marker not in s: raise SystemExit('dance helper insertion marker missing')
    s=s.replace(helper_marker,helper+helper_marker,1)

# Mark the intent so the normal reply-wave gesture is skipped for dance commands.
old='''            if builtin:\n                reply = builtin["reply"]\n                tts_reply = builtin["tts_text"]\n                meta = {\n'''
new='''            dance_request = False\n            if builtin:\n                reply = builtin["reply"]\n                tts_reply = builtin["tts_text"]\n                dance_request = builtin.get("intent") == "assistant_random_dance"\n                meta = {\n'''
if old not in s: raise SystemExit('builtin loop block missing')
s=s.replace(old,new,1)

# Skip the generic hand-wave for a dance command: the dance itself is the motion.
old='''            gesture_started = _assistant_start_reply_gesture(slot)\n'''
new='''            gesture_started = False if dance_request else _assistant_start_reply_gesture(slot)\n'''
if old not in s: raise SystemExit('reply gesture line missing')
s=s.replace(old,new,1)

# After confirmation TTS completes, start one random dance and wait until done.
old='''            if not _assistant_wait_for_tts_completion(slot, tts_job, tts_reply, stop_event):\n                if stop_event.is_set():\n                    break\n'''
new='''            if not _assistant_wait_for_tts_completion(slot, tts_job, tts_reply, stop_event):\n                if stop_event.is_set():\n                    break\n            if dance_request and not stop_event.is_set():\n                try:\n                    dance_job = _assistant_start_random_dance(slot, robot_id)\n                    sequence = dance_job.get("sequence")\n                    _assistant_update(\n                        robot_id,\n                        phase="dancing",\n                        active_dance=dance_job.get("action_name"),\n                        last_error=None,\n                    )\n                    _assistant_wait_for_action_completion(slot, sequence, stop_event, timeout=45.0)\n                except Exception as exc:\n                    log.warning("Assistant random dance failed robot=%s: %s", robot_id, exc)\n                    _assistant_update(robot_id, last_error=f"Dance failed: {exc}")\n'''
if old not in s: raise SystemExit('tts completion block missing')
s=s.replace(old,new,1)

p.write_text(s,encoding='utf-8',newline='\n')
print('PATCHED',p)
print('BACKUP',bak)
