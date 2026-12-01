from pathlib import Path
import shutil

b=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=b.with_name('bridge.pre-bilingual-asr-bias.py')
if not bak.exists(): shutil.copy2(b,bak)
s=b.read_text(encoding='utf-8-sig')

if 'ALPHA_MINI_COMMAND_ASR_HINTS' not in s:
    anchor='ALPHA_AI_TIMEOUT_SECONDS = max(45.0, min(float(os.getenv("ALPHA_MINI_AI_TIMEOUT_SECONDS", "90")), 180.0))\n'
    hint='''ALPHA_MINI_COMMAND_ASR_HINTS = os.getenv(\n    "ALPHA_MINI_COMMAND_ASR_HINTS",\n    "Dong Nai City Dong Nai DNTU Bien Hoa Vietnam Viet Nam thanh pho dai hoc cong nghe",\n).strip()[:120]\n'''
    if anchor not in s: raise SystemExit('timeout anchor missing')
    s=s.replace(anchor,anchor+hint,1)

old='''def _assistant_asr(slot: dict[str, Any], time_limit_ms: int, asr_text: str = "") -> str:\n    try:\n        result = worker_request_at(\n            slot["base_url"],\n            "/api/speech/recognise",\n            method="POST",\n            payload={"time_limit_ms": int(time_limit_ms), "asr_text": str(asr_text or "")[:120]},\n            timeout=max(20.0, time_limit_ms / 1000.0 + 18.0),\n        )\n'''
new='''def _assistant_asr(\n    slot: dict[str, Any],\n    time_limit_ms: int,\n    asr_text: str = "",\n    *,\n    wake_bias: bool = False,\n) -> str:\n    try:\n        result = worker_request_at(\n            slot["base_url"],\n            "/api/speech/recognise",\n            method="POST",\n            payload={\n                "time_limit_ms": int(time_limit_ms),\n                "asr_text": str(asr_text or "")[:120],\n                "stop_tts_before": not bool(wake_bias),\n            },\n            timeout=max(20.0, time_limit_ms / 1000.0 + 18.0),\n        )\n'''
if old not in s: raise SystemExit('assistant_asr block missing')
s=s.replace(old,new,1)

s=s.replace('''def _assistant_collect_command(slot: dict[str, Any], first_text: str, stop_event: threading.Event) -> str:\n''','''def _assistant_collect_command(\n    slot: dict[str, Any],\n    first_text: str,\n    stop_event: threading.Event,\n    asr_hints: str = "",\n) -> str:\n''',1)
s=s.replace('''        continuation = _assistant_asr(slot, 4500)\n''','''        continuation = _assistant_asr(slot, 5500, asr_text=asr_hints, wake_bias=False)\n''',1)
s=s.replace('''                heard = _assistant_asr(slot, wake_ms, asr_text=wake_word)\n''','''                heard = _assistant_asr(slot, wake_ms, asr_text=wake_word, wake_bias=True)\n''',1)
s=s.replace('''                command = _assistant_asr(slot, command_ms)\n''','''                command = _assistant_asr(\n                    slot, command_ms, asr_text=ALPHA_MINI_COMMAND_ASR_HINTS, wake_bias=False\n                )\n''',1)
s=s.replace('''                    command = _assistant_collect_command(slot, command, stop_event)\n''','''                    command = _assistant_collect_command(\n                        slot, command, stop_event, ALPHA_MINI_COMMAND_ASR_HINTS\n                    )\n''',1)
needle='''            _assistant_update(robot_id, phase="listening_command", last_error=None)\n            try:\n'''
if needle in s and 'Assistant command ASR bias' not in s:
    s=s.replace(needle,'''            _assistant_update(robot_id, phase="listening_command", last_error=None)\n            log.info("Assistant command ASR bias robot=%s hints=%r", robot_id, ALPHA_MINI_COMMAND_ASR_HINTS)\n            try:\n''',1)
b.write_text(s,encoding='utf-8')
print('BRIDGE_PATCHED')

w=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\workers\windows_alpha_worker.py')
wbak=w.with_name('windows_alpha_worker.pre-bilingual-asr-bias.py')
if not wbak.exists(): shutil.copy2(w,wbak)
ws=w.read_text(encoding='utf-8-sig')
ws=ws.replace('''def recognise_robot_speech(time_limit_ms: int = 5000, asr_text: str = ""):\n''','''def recognise_robot_speech(\n    time_limit_ms: int = 5000,\n    asr_text: str = "",\n    stop_tts_before: bool = True,\n):\n''',1)
old='''        # Manual/free-form ASR should silence robot speech first. Wake-biased\n        # recognition (asr_text is set) is re-armed only after assistant TTS has\n        # completed, so skipping this serial round-trip makes repeated wake\n        # detection noticeably faster.\n        if not asr_text:\n            try:\n                run(sdk.stop_tts(), timeout=5)\n            except Exception:\n                pass\n'''
new='''        # Command recognition may also use asrText phrase bias. TTS handling\n        # is therefore explicit instead of inferred from asr_text.\n        if stop_tts_before:\n            try:\n                run(sdk.stop_tts(), timeout=5)\n            except Exception:\n                pass\n'''
if old not in ws: raise SystemExit('worker tts block missing')
ws=ws.replace(old,new,1)
needle='''            asr_text = str(data.get("asr_text", "") or "").strip()[:120]\n            try:\n                result = recognise_robot_speech(time_limit_ms, asr_text=asr_text)\n'''
repl='''            asr_text = str(data.get("asr_text", "") or "").strip()[:120]\n            stop_tts_before = bool(data.get("stop_tts_before", True))\n            try:\n                result = recognise_robot_speech(\n                    time_limit_ms, asr_text=asr_text, stop_tts_before=stop_tts_before\n                )\n'''
if needle not in ws: raise SystemExit('worker endpoint marker missing')
ws=ws.replace(needle,repl,1)
w.write_text(ws,encoding='utf-8')
print('WORKER_PATCHED')
print('BACKUPS',bak,wbak)
