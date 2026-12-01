from pathlib import Path
import shutil
w=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\workers\windows_alpha_worker.py')
bak=w.with_name('windows_alpha_worker.pre-final-command-asr.py')
if not bak.exists(): shutil.copy2(w,bak)
s=w.read_text(encoding='utf-8-sig')
marker='''async def _recognise_robot_speech_async(time_limit_ms: int, asr_text: str = ""):\n'''
if 'async def _recognise_robot_speech_serial_async' not in s:
    idx=s.index(marker)
    # insert serial helper immediately before public wrapper, after existing async helper block
    end=s.index('\n\ndef recognise_robot_speech(', idx)
    helper=r'''

async def _recognise_robot_speech_serial_async(time_limit_ms: int):
    """Use the SDK serial ASR request so command recognition returns the final result."""
    from mini.apis.api_sence import StartSpeechRecognise
    try:
        result = await StartSpeechRecognise(True, time_limit=time_limit_ms, asr_text="").execute()
    except asyncio.TimeoutError:
        return None, "timeout"
    if isinstance(result, tuple) and len(result) >= 2:
        response = result[1]
    else:
        response = result
    return response, "Success" if response is not None else "timeout"
'''
    s=s[:end]+helper+s[end:]
old='''        response, sdk_status = run(\n            _recognise_robot_speech_async(time_limit_ms, asr_text=asr_text),\n            timeout=max(20, time_limit_ms / 1000.0 + 15),\n        )\n'''
new='''        if asr_text:\n            # Wake-word mode: observer/non-serial recognition reacts quickly.\n            response, sdk_status = run(\n                _recognise_robot_speech_async(time_limit_ms, asr_text=asr_text),\n                timeout=max(20, time_limit_ms / 1000.0 + 15),\n            )\n        else:\n            # Command mode: serial recognition waits for the SDK's final ASR result\n            # instead of taking the first observer callback/partial transcript.\n            response, sdk_status = run(\n                _recognise_robot_speech_serial_async(time_limit_ms),\n                timeout=max(20, time_limit_ms / 1000.0 + 15),\n            )\n'''
if old not in s: raise SystemExit('recognition dispatch block not found')
s=s.replace(old,new,1)
# Add safe local log of recognised text.
needle='''    text = str(_protobuf_field(response, "text", "") or "").strip()\n    result_code = int(_protobuf_field(response, "resultCode", 0) or 0)\n'''
repl='''    text = str(_protobuf_field(response, "text", "") or "").strip()\n    result_code = int(_protobuf_field(response, "resultCode", 0) or 0)\n    logger.info("ASR result mode=%s text=%r code=%s", "wake" if asr_text else "command-final", text, result_code)\n'''
if needle not in s: raise SystemExit('result marker not found')
s=s.replace(needle,repl,1)
w.write_text(s,encoding='utf-8')
print('WORKER_PATCHED',bak)

b=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bbak=b.with_name('bridge.pre-command-asr-log.py')
if not bbak.exists(): shutil.copy2(b,bbak)
bs=b.read_text(encoding='utf-8-sig')
needle='''            command = str(command or "").strip()\n            if not command or stop_event.is_set():\n'''
repl='''            command = str(command or "").strip()\n            log.info("Assistant command ASR robot=%s text=%r", robot_id, command)\n            if not command or stop_event.is_set():\n'''
if needle not in bs: raise SystemExit('command log marker not found')
bs=bs.replace(needle,repl,1)
b.write_text(bs,encoding='utf-8')
print('BRIDGE_PATCHED',bbak)
