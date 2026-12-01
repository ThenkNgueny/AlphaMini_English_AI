from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-multi-assistant.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')

# Persistent per-robot assistant intent.
if 'ASSISTANT_TARGETS_PATH' not in s:
    s=s.replace('ASSISTANT_REPLY_CACHE_PATH = APP_ROOT / "runtime" / "assistant_reply_cache.json"\n',
                'ASSISTANT_REPLY_CACHE_PATH = APP_ROOT / "runtime" / "assistant_reply_cache.json"\nASSISTANT_TARGETS_PATH = APP_ROOT / "runtime" / "assistant_targets.json"\n_assistant_targets_lock = threading.RLock()\n_assistant_targets_cache: dict[str, bool] | None = None\n',1)

marker='def _assistant_status(robot_id: str) -> dict[str, Any]:\n'
if 'def _assistant_targets_load' not in s:
    helper=r'''def _assistant_targets_load() -> dict[str, bool]:
    global _assistant_targets_cache
    with _assistant_targets_lock:
        if _assistant_targets_cache is not None:
            return _assistant_targets_cache
        data: dict[str, bool] = {}
        if ASSISTANT_TARGETS_PATH.is_file():
            try:
                raw = json.loads(ASSISTANT_TARGETS_PATH.read_text(encoding="utf-8"))
                values = raw.get("targets") if isinstance(raw, dict) else {}
                if isinstance(values, dict):
                    data = {str(k): bool(v) for k, v in values.items()}
            except Exception as exc:
                log.warning("Could not load assistant targets: %s", exc)
        _assistant_targets_cache = data
        return _assistant_targets_cache


def _assistant_targets_save() -> None:
    with _assistant_targets_lock:
        values = dict(_assistant_targets_load())
        try:
            ASSISTANT_TARGETS_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = ASSISTANT_TARGETS_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps({"schema": 1, "targets": values}, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, ASSISTANT_TARGETS_PATH)
        except Exception as exc:
            log.warning("Could not save assistant targets: %s", exc)


def _robot_auto_listen(robot_id: str) -> bool:
    rid = str(robot_id)
    with _assistant_targets_lock:
        values = _assistant_targets_load()
        if rid in values:
            return bool(values[rid])
    with _assistant_config_lock:
        return bool(_assistant_config.get("auto_listen", True))


def _set_robot_auto_listen(robot_id: str, enabled: bool) -> None:
    with _assistant_targets_lock:
        values = _assistant_targets_load()
        values[str(robot_id)] = bool(enabled)
        _assistant_targets_save()


def _assistant_fleet_status() -> dict[str, Any]:
    fleet = robot_list()
    rows = []
    running_count = 0
    for robot in fleet:
        rid = str(robot.get("robot_id") or "")
        if not rid:
            continue
        status = _assistant_status(rid)
        running = bool(status.get("running"))
        running_count += int(running)
        rows.append({
            "robot_id": rid,
            "name": robot.get("name") or "Alpha Mini",
            "address": robot.get("address") or robot.get("ip") or "",
            "connected": bool(robot.get("connected")),
            "worker_port": robot.get("worker_port"),
            "auto_listen": _robot_auto_listen(rid),
            "assistant": status,
        })
    return {
        "robots": rows,
        "robot_count": len(rows),
        "connected_count": sum(1 for row in rows if row["connected"]),
        "running_count": running_count,
        "worker_pool_size": ALPHA_WORKER_POOL_SIZE,
    }


'''
    if marker not in s: raise SystemExit('assistant status marker not found')
    s=s.replace(marker,helper+marker,1)

# Surface per-robot auto-listen in status.
needle='''        session["running"] = bool(session.get("running") and thread and thread.is_alive())\n        return session\n'''
repl='''        session["running"] = bool(session.get("running") and thread and thread.is_alive())\n        session["auto_listen"] = _robot_auto_listen(robot_id)\n        return session\n'''
if needle not in s: raise SystemExit('assistant status body marker not found')
s=s.replace(needle,repl,1)

# Auto-resume must be per robot.
old='''def _maybe_auto_start_assistant(robot_id: str) -> None:\n    with _assistant_config_lock:\n        enabled = bool(_assistant_config.get("auto_listen", True))\n    if not enabled:\n        return\n'''
new='''def _maybe_auto_start_assistant(robot_id: str) -> None:\n    if not _robot_auto_listen(robot_id):\n        return\n'''
if old not in s: raise SystemExit('auto resume marker not found')
s=s.replace(old,new,1)

# Fleet GET status endpoint.
needle='''            if path == "/api/assistant/config":\n                return self._json(200, {"ok": True, "config": _assistant_config_snapshot()})\n'''
repl='''            if path == "/api/assistant/config":\n                return self._json(200, {"ok": True, "config": _assistant_config_snapshot()})\n            if path == "/api/assistant/fleet/status":\n                return self._json(200, {"ok": True, **_assistant_fleet_status()})\n'''
if needle not in s: raise SystemExit('assistant GET endpoint marker not found')
s=s.replace(needle,repl,1)

# Bulk routes before single-robot assistant routes.
needle='''            if path.startswith("/api/robots/") and path.endswith("/assistant/start"):\n'''
if 'if path == "/api/assistant/fleet/start":' not in s:
    bulk=r'''            if path == "/api/robots/connect-many":
                requested = data.get("robot_ids")
                requested_ids = [str(x) for x in requested] if isinstance(requested, list) else []
                with _state_lock:
                    candidates = [dict(row) for row in robots.values() if row.get("robot_id")]
                if requested_ids:
                    wanted = set(requested_ids)
                    candidates = [row for row in candidates if str(row.get("robot_id")) in wanted]
                else:
                    candidates = [row for row in candidates if not row.get("connected")]
                def connect_one(row: dict[str, Any]) -> dict[str, Any]:
                    rid = str(row.get("robot_id") or "")
                    try:
                        ok = connect_robot(row)
                        latest = dict(robots.get(rid) or row)
                        return {"robot_id": rid, "ok": ok, "connected": ok, "worker_port": latest.get("worker_port"), "error": None if ok else latest.get("last_health_error")}
                    except Exception as exc:
                        return {"robot_id": rid, "ok": False, "connected": False, "error": str(exc)}
                results = list(BROADCAST_EXECUTOR.map(connect_one, candidates)) if candidates else []
                return self._json(200, {"ok": all(x.get("ok") for x in results) if results else True, "results": results, "requested_count": len(candidates), "connected_count": sum(1 for x in results if x.get("connected")), "worker_pool_size": ALPHA_WORKER_POOL_SIZE})

            if path == "/api/robots/disconnect-many":
                requested = data.get("robot_ids")
                requested_ids = [str(x) for x in requested] if isinstance(requested, list) else []
                with _state_lock:
                    if requested_ids:
                        target_ids = [rid for rid in requested_ids if rid in robots]
                    else:
                        target_ids = [rid for rid, row in robots.items() if row.get("connected")]
                def disconnect_one(rid: str) -> dict[str, Any]:
                    try:
                        ok = disconnect_robot(rid)
                        return {"robot_id": rid, "ok": ok, "connected": False}
                    except Exception as exc:
                        return {"robot_id": rid, "ok": False, "error": str(exc)}
                results = list(BROADCAST_EXECUTOR.map(disconnect_one, target_ids)) if target_ids else []
                return self._json(200, {"ok": all(x.get("ok") for x in results) if results else True, "results": results})

            if path == "/api/assistant/fleet/start":
                requested = data.get("robot_ids")
                requested_ids = [str(x) for x in requested] if isinstance(requested, list) else []
                with _state_lock:
                    if requested_ids:
                        target_ids = [rid for rid in requested_ids if rid in robots and robots[rid].get("connected")]
                    else:
                        target_ids = [rid for rid, row in robots.items() if row.get("connected")]
                def start_one(rid: str) -> dict[str, Any]:
                    _set_robot_auto_listen(rid, True)
                    try:
                        status = _assistant_start(rid)
                        return {"robot_id": rid, "ok": True, "assistant": status}
                    except Exception as exc:
                        return {"robot_id": rid, "ok": False, "error": str(exc), "assistant": _assistant_status(rid)}
                results = list(BROADCAST_EXECUTOR.map(start_one, target_ids)) if target_ids else []
                return self._json(200, {"ok": all(x.get("ok") for x in results) if results else True, "results": results, "running_count": sum(1 for x in results if (x.get("assistant") or {}).get("running")), "target_count": len(target_ids)})

            if path == "/api/assistant/fleet/stop":
                requested = data.get("robot_ids")
                requested_ids = [str(x) for x in requested] if isinstance(requested, list) else []
                with _state_lock:
                    if requested_ids:
                        target_ids = [rid for rid in requested_ids if rid in robots]
                    else:
                        target_ids = [rid for rid in robots if _assistant_status(rid).get("running")]
                def stop_one(rid: str) -> dict[str, Any]:
                    _set_robot_auto_listen(rid, False)
                    try:
                        status = _assistant_stop(rid)
                        return {"robot_id": rid, "ok": True, "assistant": status}
                    except Exception as exc:
                        return {"robot_id": rid, "ok": False, "error": str(exc), "assistant": _assistant_status(rid)}
                results = list(BROADCAST_EXECUTOR.map(stop_one, target_ids)) if target_ids else []
                return self._json(200, {"ok": all(x.get("ok") for x in results) if results else True, "results": results, "target_count": len(target_ids)})

'''
    if needle not in s: raise SystemExit('single assistant route marker not found')
    s=s.replace(needle,bulk+needle,1)

# Single start/stop only affect that robot.
s=s.replace('''                    _set_auto_listen(True)\n                    return self._json(200, {"ok": True, "assistant": _assistant_start(rid)})\n''','''                    _set_robot_auto_listen(rid, True)\n                    return self._json(200, {"ok": True, "assistant": _assistant_start(rid)})\n''',1)
s=s.replace('''                    _set_auto_listen(False)\n                    return self._json(200, {"ok": True, "assistant": _assistant_stop(rid)})\n''','''                    _set_robot_auto_listen(rid, False)\n                    return self._json(200, {"ok": True, "assistant": _assistant_stop(rid)})\n''',1)

p.write_text(s,encoding='utf-8')
print('PATCHED',p)
print('BACKUP',bak)
