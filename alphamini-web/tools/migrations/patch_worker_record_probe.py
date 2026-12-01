from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\workers\windows_alpha_worker.py')
bak=p.with_name('windows_alpha_worker.pre-record-probe.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')
marker='def stop_robot_speech_recognition():\n'
if 'def record_robot_audio_probe' not in s:
    helper=r'''def record_robot_audio_probe(time_limit_ms: int = 2500):
    """Record a short clip with the robot microphone and return the SDK file id."""
    _require_connected_robot()
    time_limit_ms = max(1000, min(int(time_limit_ms), 15000))
    from mini.apis.api_sound import RobotAudioStartRecord, RobotAudioStopRecord
    from mini.apis.base_api import MiniApiResultType
    with speech_lock:
        try:
            stop_robot_speech_recognition()
        except Exception:
            pass
        try:
            run(sdk.stop_tts(), timeout=5)
        except Exception:
            pass
        result_type, response = run(
            RobotAudioStartRecord(True, time_limit=time_limit_ms).execute(),
            timeout=max(10, time_limit_ms / 1000.0 + 8),
        )
        if result_type != MiniApiResultType.Success or response is None:
            return {"ok": False, "error": "record start failed", "time_limit_ms": time_limit_ms}
        file_id = str(_protobuf_field(response, "id", "") or "").strip()
        ok = bool(_protobuf_field(response, "isSuccess", False))
        result_code = int(_protobuf_field(response, "resultCode", 0) or 0)
        # Allow the configured capture to finish, then send STOP to flush/finalize
        # firmware that does not auto-close the file immediately.
        time.sleep(time_limit_ms / 1000.0 + 0.35)
        try:
            run(RobotAudioStopRecord(True).execute(), timeout=8)
        except Exception:
            pass
    return {
        "ok": ok,
        "id": file_id,
        "result_code": result_code,
        "time_limit_ms": time_limit_ms,
    }


'''
    if marker not in s: raise SystemExit('stop speech marker missing')
    s=s.replace(marker,helper+marker,1)

endpoint='''        if path == "/api/speech/stop":\n'''
if 'if path == "/api/audio/record-probe":' not in s:
    block=r'''        if path == "/api/audio/record-probe":
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            try:
                limit = int(data.get("time_limit_ms", 2500))
            except (TypeError, ValueError):
                return self.send_json(400, {"ok": False, "error": "invalid time_limit_ms"})
            try:
                result = record_robot_audio_probe(limit)
                return self.send_json(200 if result.get("ok") else 502, result)
            except Exception as exc:
                return self.send_json(500, {"ok": False, "error": str(exc)})

'''
    if endpoint not in s: raise SystemExit('speech stop endpoint marker missing')
    s=s.replace(endpoint,block+endpoint,1)
p.write_text(s,encoding='utf-8')
print('PATCHED',p)
print('BACKUP',bak)
