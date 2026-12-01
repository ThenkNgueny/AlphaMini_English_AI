from pathlib import Path
import shutil

root=Path(r'D:\KB\english-robot-rag\alphamini-web')
b=root/'backend'/'bridge.py'
bak=b.with_name('bridge.pre-clear-assistant-history.py')
if not bak.exists(): shutil.copy2(b,bak)
s=b.read_text(encoding='utf-8-sig')

# Backend helper: clear conversation state while preserving running/listening state.
marker='''def _assistant_status(robot_id: str) -> dict[str, Any]:\n'''
if 'def _assistant_clear_history(' not in s:
    helper=r'''def _assistant_clear_history(robot_id: str) -> dict[str, Any]:
    """Clear only conversation context for one robot.

    Connection, worker assignment, auto-listen and the current assistant thread
    are intentionally preserved so clearing history never stops Hello Mini.
    """
    rid = str(robot_id)
    with _assistant_sessions_lock:
        session = _assistant_session(rid)
        session["history"] = []
        session["turn_count"] = 0
        session["last_heard"] = ""
        session["last_user_text"] = ""
        session["last_reply"] = ""
        session["last_response_id"] = None
        session["active_dance"] = None
        session["last_error"] = None
        session["updated_at"] = time.time()
        snapshot = dict(session)
        snapshot.pop("history", None)
        thread = _assistant_threads.get(rid)
        snapshot["running"] = bool(snapshot.get("running") and thread and thread.is_alive())
        snapshot["auto_listen"] = _robot_auto_listen(rid)
    _publish_event(
        "assistant",
        {
            "robot_id": rid,
            "phase": snapshot.get("phase"),
            "running": bool(snapshot.get("running")),
            "history_cleared": True,
        },
    )
    log.info("Assistant history cleared robot=%s running=%s phase=%s", rid, snapshot.get("running"), snapshot.get("phase"))
    return snapshot


'''
    if marker not in s: raise SystemExit('assistant status marker missing')
    s=s.replace(marker,helper+marker,1)

# POST route before start/stop routes.
route_marker='''            if path.startswith("/api/robots/") and path.endswith("/assistant/start"):\n'''
if 'path.endswith("/assistant/history/clear")' not in s:
    route=r'''            if path.startswith("/api/robots/") and path.endswith("/assistant/history/clear"):
                rid = path.split("/")[3]
                if rid not in robots:
                    return self._json(404, {"ok": False, "error": "Robot not found"})
                try:
                    return self._json(
                        200,
                        {
                            "ok": True,
                            "robot_id": rid,
                            "assistant": _assistant_clear_history(rid),
                        },
                    )
                except Exception as exc:
                    log.exception("Clearing assistant history failed robot=%s", rid)
                    return self._json(500, {"ok": False, "robot_id": rid, "error": str(exc)})

'''
    if route_marker not in s: raise SystemExit('assistant start route marker missing')
    s=s.replace(route_marker,route+route_marker,1)

b.write_text(s,encoding='utf-8',newline='\n')
print('BACKEND_PATCHED',b)
print('BACKUP',bak)
