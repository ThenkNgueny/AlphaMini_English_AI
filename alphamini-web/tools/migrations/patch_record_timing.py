from pathlib import Path
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\workers\windows_alpha_worker.py')
s=p.read_text(encoding='utf-8-sig')
old='''        result_type, response = run(\n            RobotAudioStartRecord(True, time_limit=time_limit_ms).execute(),\n            timeout=max(10, time_limit_ms / 1000.0 + 8),\n        )\n        if result_type != MiniApiResultType.Success or response is None:\n            return {"ok": False, "error": "record start failed", "time_limit_ms": time_limit_ms}\n        file_id = str(_protobuf_field(response, "id", "") or "").strip()\n        ok = bool(_protobuf_field(response, "isSuccess", False))\n        result_code = int(_protobuf_field(response, "resultCode", 0) or 0)\n        # Allow the configured capture to finish, then send STOP to flush/finalize\n        # firmware that does not auto-close the file immediately.\n        time.sleep(time_limit_ms / 1000.0 + 0.35)\n        try:\n            run(RobotAudioStopRecord(True).execute(), timeout=8)\n        except Exception:\n            pass\n'''
new='''        start_at = time.monotonic()\n        result_type, response = run(\n            RobotAudioStartRecord(True, time_limit=time_limit_ms).execute(),\n            timeout=max(10, time_limit_ms / 1000.0 + 8),\n        )\n        start_elapsed = time.monotonic() - start_at\n        if result_type != MiniApiResultType.Success or response is None:\n            return {"ok": False, "error": "record start failed", "time_limit_ms": time_limit_ms, "start_elapsed": round(start_elapsed, 3)}\n        file_id = str(_protobuf_field(response, "id", "") or "").strip()\n        ok = bool(_protobuf_field(response, "isSuccess", False))\n        result_code = int(_protobuf_field(response, "resultCode", 0) or 0)\n        # Diagnostic probe keeps the historical delay so we can measure how\n        # START behaves on this firmware before choosing the production path.\n        time.sleep(time_limit_ms / 1000.0 + 0.35)\n        stop_at = time.monotonic()\n        try:\n            run(RobotAudioStopRecord(True).execute(), timeout=8)\n        except Exception:\n            pass\n        stop_elapsed = time.monotonic() - stop_at\n'''
if old not in s: raise SystemExit('record timing block not found')
s=s.replace(old,new,1)
old2='''        "time_limit_ms": time_limit_ms,\n    }\n'''
new2='''        "time_limit_ms": time_limit_ms,\n        "start_elapsed": round(start_elapsed, 3),\n        "stop_elapsed": round(stop_elapsed, 3),\n    }\n'''
pos=s.index('def record_robot_audio_probe')
sub=s[pos:]
if old2 not in sub: raise SystemExit('record return marker not found')
sub=sub.replace(old2,new2,1)
s=s[:pos]+sub
p.write_text(s,encoding='utf-8')
print('TIMING_PATCHED')
