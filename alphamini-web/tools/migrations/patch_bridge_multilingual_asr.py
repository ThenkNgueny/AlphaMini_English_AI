from pathlib import Path
import shutil,json
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-multilingual-asr.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')
# constants
old='''ALPHA_MINI_COMMAND_ASR_HINTS = os.getenv(\n    "ALPHA_MINI_COMMAND_ASR_HINTS",\n    "Dong Nai City Dong Nai DNTU Bien Hoa Vietnam Viet Nam thanh pho dai hoc cong nghe",\n).strip()[:120]\n'''
new='''ALPHA_MINI_COMMAND_ASR_HINTS = os.getenv(\n    "ALPHA_MINI_COMMAND_ASR_HINTS",\n    "Đồng Nai City, Đồng Nai, DNTU, Biên Hòa, Dong Nai Technology University, Vietnam, Việt Nam",\n).strip()[:800]\nALPHA_MULTILINGUAL_ASR_ENABLED = os.getenv("ALPHA_MULTILINGUAL_ASR_ENABLED", "true").lower() == "true"\n'''
if old not in s: raise SystemExit('ASR hint constant block missing')
s=s.replace(old,new,1)
# helper after assistant_asr
end=s.index('\n\ndef _assistant_wake_source_from_heard',s.index('def _assistant_asr('))
if 'def _assistant_command_asr(' not in s:
    helper=r'''


def _assistant_command_asr(slot: dict[str, Any], time_limit_ms: int) -> str:
    """Prefer PC-side multilingual Whisper for the post-wake command."""
    if ALPHA_MULTILINGUAL_ASR_ENABLED:
        try:
            result = worker_request_at(
                slot["base_url"],
                "/api/speech/recognise-multilingual",
                method="POST",
                payload={
                    "time_limit_ms": int(time_limit_ms),
                    "initial_prompt": ALPHA_MINI_COMMAND_ASR_HINTS,
                },
                timeout=max(25.0, time_limit_ms / 1000.0 + 22.0),
            )
            text = str(result.get("text") or "").strip()
            if result.get("ok"):
                log.info(
                    "Assistant multilingual ASR worker=%s lang=%s text=%r record=%.2fs transcribe=%.2fs total=%.2fs",
                    slot.get("port"), result.get("language"), text,
                    float(result.get("record_seconds") or 0.0),
                    float(result.get("transcribe_seconds") or 0.0),
                    float(result.get("elapsed_seconds") or 0.0),
                )
                return text
            if result.get("captured"):
                log.warning("Multilingual ASR captured audio but failed: %s", result.get("error"))
                return ""
            log.info("Multilingual ASR did not capture audio; falling back: %s", result.get("error"))
        except HTTPError as exc:
            if exc.code not in {404, 503}:
                log.warning("Multilingual ASR HTTP %s after command request", exc.code)
                return ""
            log.info("Multilingual ASR unavailable (HTTP %s); using robot ASR", exc.code)
        except Exception as exc:
            log.info("Multilingual ASR unavailable; using robot ASR: %s", exc)
    return _assistant_asr(
        slot, time_limit_ms,
        asr_text=ALPHA_MINI_COMMAND_ASR_HINTS[:120],
        wake_bias=False,
    )
'''
    s=s[:end]+helper+s[end:]
# command call
old='''                command = _assistant_asr(\n                    slot, command_ms, asr_text=ALPHA_MINI_COMMAND_ASR_HINTS, wake_bias=False\n                )\n'''
new='''                command = _assistant_command_asr(slot, command_ms)\n'''
if old not in s: raise SystemExit('command ASR call missing')
s=s.replace(old,new,1)
# continuation use multilingual too; parameter kept for compatibility
old='''        continuation = _assistant_asr(slot, 5500, asr_text=asr_hints, wake_bias=False)\n'''
new='''        continuation = _assistant_command_asr(slot, 4000)\n'''
if old not in s: raise SystemExit('continuation ASR call missing')
s=s.replace(old,new,1)
p.write_text(s,encoding='utf-8')
# Set 5s command capture in persisted config.
cfg=Path(r'D:\KB\english-robot-rag\alphamini-web\config\assistant.json')
d=json.loads(cfg.read_text(encoding='utf-8-sig'))
d['command_window_ms']=5000
cfg.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')
print('BRIDGE_MULTILINGUAL_PATCHED')
print('BACKUP',bak)
print('COMMAND_WINDOW_MS',d['command_window_ms'])
