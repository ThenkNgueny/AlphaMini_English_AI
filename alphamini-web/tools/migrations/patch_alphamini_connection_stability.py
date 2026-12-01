from pathlib import Path
import shutil

b=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=b.with_name('bridge.pre-connection-stability.py')
if not bak.exists(): shutil.copy2(b,bak)
s=b.read_text(encoding='utf-8-sig')

# Dedicated connection-loss exception near assistant helpers.
marker='def _assistant_asr(slot: dict[str, Any], time_limit_ms: int, asr_text: str = "") -> str:\n'
if 'class RobotConnectionLost' not in s:
    helper='''class RobotConnectionLost(RuntimeError):\n    \"\"\"Raised when the robot SDK transport is no longer usable.\"\"\"\n\n\n'''
    if marker not in s: raise SystemExit('assistant_asr marker not found')
    s=s.replace(marker,helper+marker,1)

# Replace assistant ASR error handling with status-aware handling.
start=s.index('def _assistant_asr(')
end=s.index('\n\ndef _assistant_wake_source_from_heard(', start)
old=s[start:end]
new=r'''def _assistant_asr(slot: dict[str, Any], time_limit_ms: int, asr_text: str = "") -> str:
    try:
        result = worker_request_at(
            slot["base_url"],
            "/api/speech/recognise",
            method="POST",
            payload={"time_limit_ms": int(time_limit_ms), "asr_text": str(asr_text or "")[:120]},
            timeout=max(20.0, time_limit_ms / 1000.0 + 18.0),
        )
        return str(result.get("text") or "").strip()
    except HTTPError as exc:
        details: dict[str, Any] = {}
        try:
            details = json.loads(exc.read() or b"{}")
        except Exception:
            details = {}
        sdk_status = str(details.get("sdk_status") or "").strip().lower()
        error = str(details.get("error") or "").strip()
        # A bounded ASR window ending without speech is normal while waiting
        # for the wake word. Only this case is swallowed.
        if exc.code == 502 and sdk_status == "timeout":
            return ""
        # Do not mistake transport failure for silence. Let the assistant loop
        # enter waiting_robot and reconnect before opening another ASR window.
        if exc.code in (409, 502, 503) or sdk_status in {"send_failed", "disconnected", "not_connected"}:
            raise RobotConnectionLost(error or sdk_status or f"Worker HTTP {exc.code}") from exc
        raise
    except (URLError, TimeoutError, ConnectionError, OSError) as exc:
        raise RobotConnectionLost(str(exc)) from exc
'''
s=s[:start]+new+s[end:]

# Add immediate bridge state transition helper before _slot_for_robot.
slot_marker='def _slot_for_robot(robot_id: str, *, verify: bool = True) -> dict[str, Any] | None:\n'
if 'def _mark_robot_connection_lost' not in s:
    helper=r'''def _mark_robot_connection_lost(robot_id: str, reason: str = "Robot SDK connection lost") -> None:
    now = time.time()
    changed = False
    with _state_lock:
        row = robots.get(robot_id)
        if row is None:
            return
        was_connected = bool(row.get("connected"))
        row["connected"] = False
        row["online"] = False
        row["status"] = "lost"
        row["last_health_at"] = now
        row["last_health_error"] = str(reason or "Robot SDK connection lost")[:300]
        row["missing_since"] = float(row.get("missing_since", 0) or now)
        wants_reconnect = bool(row.get("desired_connected", True)) and AUTO_RECONNECT
        row["health_state"] = "RECONNECTING" if wants_reconnect else "OFFLINE"
        if wants_reconnect:
            current_next = float(row.get("next_reconnect_at", 0) or 0)
            if current_next <= 0 or current_next > now:
                row["next_reconnect_at"] = now
        if was_connected:
            row["reconnect_count"] = int(row.get("reconnect_count", 0) or 0) + 1
        changed = was_connected or str(row.get("health_state")) == "RECONNECTING"
    if changed:
        log.warning("Robot transport lost robot=%s reason=%s", robot_id, reason)
        _publish_event("robots")
    _schedule_auto_reconnect()


'''
    if slot_marker not in s: raise SystemExit('slot marker not found')
    s=s.replace(slot_marker,helper+slot_marker,1)

# Replace slot lookup with immediate state sync on disconnected worker.
start=s.index('def _slot_for_robot(')
end=s.index('\n\ndef _assistant_session(', start)
new_slot=r'''def _slot_for_robot(robot_id: str, *, verify: bool = True) -> dict[str, Any] | None:
    with _state_lock:
        robot = robots.get(robot_id)
        address = str((robot or {}).get("address") or (robot or {}).get("ip") or "")
    matched = None
    with _worker_pool_lock:
        for slot in _worker_slots.values():
            if slot.get("robot_id") == robot_id or (address and slot.get("address") == address):
                matched = slot
                if not verify:
                    return slot
                status = _worker_status(slot, timeout=1.2)
                if status and status.get("connected"):
                    return slot
                reason = "Worker unavailable"
                if isinstance(status, dict):
                    reason = str(status.get("last_error") or status.get("error") or reason)
                elif slot.get("last_health_error"):
                    reason = str(slot.get("last_health_error"))
                break
    if matched is not None and verify:
        _mark_robot_connection_lost(robot_id, reason)
    return None
'''
s=s[:start]+new_slot+s[end:]

# Assistant wake ASR: connection loss enters waiting_robot instead of tight retry.
old='''            try:\n                heard = _assistant_asr(slot, wake_ms, asr_text=wake_word)\n            except Exception as exc:\n                _assistant_update(robot_id, phase="waiting_wake", last_error=str(exc))\n                if stop_event.wait(0.8):\n                    break\n                continue\n'''
new='''            try:\n                heard = _assistant_asr(slot, wake_ms, asr_text=wake_word)\n            except RobotConnectionLost as exc:\n                _mark_robot_connection_lost(robot_id, str(exc))\n                _assistant_update(robot_id, phase="waiting_robot", last_error=str(exc))\n                if stop_event.wait(1.0):\n                    break\n                continue\n            except Exception as exc:\n                _assistant_update(robot_id, phase="waiting_wake", last_error=str(exc))\n                if stop_event.wait(0.8):\n                    break\n                continue\n'''
if old not in s: raise SystemExit('wake ASR catch block not found')
s=s.replace(old,new,1)

# Command ASR: same handling.
old='''            try:\n                command = _assistant_asr(slot, command_ms)\n            except Exception as exc:\n                _assistant_update(robot_id, phase="waiting_wake", last_error=str(exc))\n                continue\n'''
new='''            try:\n                command = _assistant_asr(slot, command_ms)\n            except RobotConnectionLost as exc:\n                _mark_robot_connection_lost(robot_id, str(exc))\n                _assistant_update(robot_id, phase="waiting_robot", last_error=str(exc))\n                if stop_event.wait(1.0):\n                    break\n                continue\n            except Exception as exc:\n                _assistant_update(robot_id, phase="waiting_wake", last_error=str(exc))\n                continue\n'''
if old not in s: raise SystemExit('command ASR catch block not found')
s=s.replace(old,new,1)

b.write_text(s,encoding='utf-8')
print('BRIDGE_PATCHED', bak)

# Worker: immediately mark transport dead when ASR cannot even be sent.
w=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\workers\windows_alpha_worker.py')
wbak=w.with_name('windows_alpha_worker.pre-connection-stability.py')
if not wbak.exists(): shutil.copy2(w,wbak)
ws=w.read_text(encoding='utf-8-sig')
needle='''    if response is None:\n        return {\n            "ok": False,\n'''
repl='''    if response is None:\n        if sdk_status != "timeout":\n            with lock:\n                state["connected"] = False\n                state["last_error"] = f"Speech recognition transport failed ({sdk_status})"\n                state["last_seen"] = time.time()\n            _invalidate_runtime_caches()\n        return {\n            "ok": False,\n'''
if needle not in ws: raise SystemExit('worker response-none marker not found')
ws=ws.replace(needle,repl,1)
w.write_text(ws,encoding='utf-8')
print('WORKER_PATCHED', wbak)

# Startup timings: faster supervisor/bridge health detection without aggressive discovery churn.
sp=Path(r'D:\KB\english-robot-rag\alphamini-web\scripts\start.ps1')
sbak=sp.with_name('start.pre-connection-stability.ps1')
if not sbak.exists(): shutil.copy2(sp,sbak)
ss=sp.read_text(encoding='utf-8-sig')
anchor="$env:ALPHA_MINI_BLE_HOST = '127.0.0.1'\n"
settings="""$env:ALPHA_AUTO_CONNECT_INTERVAL = '1.5'\n$env:ALPHA_MINI_HEARTBEAT_INTERVAL = '1.5'\n$env:ALPHA_MINI_RECONNECT_BASE_DELAY = '1.0'\n"""
if 'ALPHA_MINI_HEARTBEAT_INTERVAL' not in ss:
    if anchor not in ss: raise SystemExit('start env anchor not found')
    ss=ss.replace(anchor,anchor+settings,1)
sp.write_text(ss,encoding='utf-8')
print('START_PATCHED', sbak)
