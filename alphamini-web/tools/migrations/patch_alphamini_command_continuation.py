from pathlib import Path
import shutil,re
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-command-continuation.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')

# Helper before assistant loop.
marker='def _assistant_loop(robot_id: str, stop_event: threading.Event) -> None:\n'
if 'def _assistant_command_needs_continuation' not in s:
    helper=r'''def _assistant_command_needs_continuation(text: str) -> bool:
    value = str(text or "").strip().lower()
    value = re.sub(r"[?.!,;:]+$", "", value).strip()
    if not value:
        return False
    exact_incomplete = {
        "do you know", "do you know about", "do you know where", "do you know who", "do you know what",
        "what is", "what's", "who is", "where is", "when is", "why is",
        "tell me about", "can you tell me", "can you tell me about",
        "have you heard of", "what do you know about",
    }
    if value in exact_incomplete:
        return True
    words = value.split()
    if len(words) <= 5 and words[-1] in {"about", "of", "in", "at", "from", "with", "for", "to", "the", "a", "an"}:
        return True
    return False


def _assistant_collect_command(slot: dict[str, Any], first_text: str, stop_event: threading.Event) -> str:
    command = str(first_text or "").strip()
    if not command or not _assistant_command_needs_continuation(command) or stop_event.is_set():
        return command
    # Alpha Mini ASR can prematurely finalize a short clause such as
    # "Do you know?". Open one short follow-up window and join the next phrase.
    if stop_event.wait(0.12):
        return command
    try:
        continuation = _assistant_asr(slot, 4500)
    except RobotConnectionLost:
        raise
    except Exception as exc:
        log.info("Assistant continuation ASR skipped: %s", exc)
        return command
    continuation = str(continuation or "").strip()
    if not continuation:
        return command
    left = re.sub(r"[?.!,;:]+$", "", command).strip()
    merged = f"{left} {continuation}".strip()
    log.info("Assistant command continuation first=%r next=%r merged=%r", command, continuation, merged)
    return merged


'''
    if marker not in s: raise SystemExit('assistant loop marker not found')
    s=s.replace(marker,helper+marker,1)

needle='''            command = str(command or "").strip()\n            log.info("Assistant command ASR robot=%s text=%r", robot_id, command)\n            if not command or stop_event.is_set():\n'''
repl='''            command = str(command or "").strip()\n            log.info("Assistant command ASR robot=%s text=%r", robot_id, command)\n            if command and not stop_event.is_set():\n                try:\n                    command = _assistant_collect_command(slot, command, stop_event)\n                except RobotConnectionLost as exc:\n                    _mark_robot_connection_lost(robot_id, str(exc))\n                    _assistant_update(robot_id, phase="waiting_robot", last_error=str(exc))\n                    if stop_event.wait(1.0):\n                        break\n                    continue\n            if not command or stop_event.is_set():\n'''
if needle not in s: raise SystemExit('command insertion marker not found')
s=s.replace(needle,repl,1)
p.write_text(s,encoding='utf-8')
print('BRIDGE_CONTINUATION_PATCHED')
print('BACKUP',bak)
