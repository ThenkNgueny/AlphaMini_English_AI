from pathlib import Path
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\workers\windows_alpha_worker.py')
s=p.read_text(encoding='utf-8-sig')
start=s.index('def record_robot_audio_probe(')
end=s.index('\n\ndef stop_robot_speech_recognition',start)
new=r'''def record_robot_audio_probe(time_limit_ms: int = 2500):
    """Record a bounded microphone clip and return the robot-side PCM file id."""
    _require_connected_robot()
    time_limit_ms = max(1000, min(int(time_limit_ms), 15000))
    from mini.apis.api_sound import RobotAudioStartRecord, RobotAudioStopRecord
    from mini.apis.base_api import MiniApiResultType
    wall_at = time.monotonic()
    with speech_lock:
        start_at = time.monotonic()
        result_type, response = run(
            RobotAudioStartRecord(True, time_limit=time_limit_ms).execute(),
            timeout=max(10, time_limit_ms / 1000.0 + 8),
        )
        start_elapsed = time.monotonic() - start_at
        if result_type != MiniApiResultType.Success or response is None:
            return {"ok": False, "error": "record start failed", "time_limit_ms": time_limit_ms, "start_elapsed": round(start_elapsed, 3)}
        file_id = str(_protobuf_field(response, "id", "") or "").strip()
        ok = bool(_protobuf_field(response, "isSuccess", False))
        result_code = int(_protobuf_field(response, "resultCode", 0) or 0)
        stop_at = time.monotonic()
        try:
            run(RobotAudioStopRecord(True).execute(), timeout=4)
        except Exception:
            pass
        stop_elapsed = time.monotonic() - stop_at
    return {
        "ok": ok,
        "id": file_id,
        "result_code": result_code,
        "time_limit_ms": time_limit_ms,
        "start_elapsed": round(start_elapsed, 3),
        "stop_elapsed": round(stop_elapsed, 3),
        "wall_elapsed": round(time.monotonic() - wall_at, 3),
    }
'''
s=s[:start]+new+s[end:]
p.write_text(s,encoding='utf-8')
print('FAST_RECORD_PATCHED')
