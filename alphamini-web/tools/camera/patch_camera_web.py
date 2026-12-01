from pathlib import Path
p=Path(r"D:\KB\english-robot-rag\alphamini-web\backend\bridge.py")
s=p.read_text(encoding="utf-8")
s=s.replace('            if path == "/assistant.html":\n                return self._html_file("assistant.html")','            if path == "/assistant.html":\n                return self._html_file("assistant.html")\n            if path == "/camera.html":\n                return self._html_file("camera.html")')
needle='            if path == "/api/robots/actions":\n'
insert='''            if path.startswith("/api/robots/") and path.endswith("/camera/status"):
                rid = path.split("/")[3]
                robot = robots.get(rid)
                if not robot:
                    return self._json(404, {"ok": False, "error": "Robot not found"})
                slot = _slot_for_robot(rid, verify=False)
                connected = bool(robot.get("connected") and slot)
                return self._json(200, {
                    "ok": True, "robot_id": rid, "connected": connected,
                    "state": "ready" if connected else "offline",
                    "transport": "agora-room", "request_command": 109, "response_command": 1109,
                    "stream_ready": False, "stream_url": None,
                    "message": "Robot connected; camera session can be requested." if connected else "Connect this Alpha Mini before starting live view.",
                })
'''
if insert not in s:s=s.replace(needle,insert+needle)
needle2='            if path.startswith("/api/robots/") and path.endswith("/volume"):\n'
insert2='''            if path.startswith("/api/robots/") and path.endswith("/camera/start"):
                rid = path.split("/")[3]
                robot = robots.get(rid)
                if not robot:
                    return self._json(404, {"ok": False, "error": "Robot not found"})
                slot = _slot_for_robot(rid, verify=True)
                if slot is None:
                    return self._json(409, {"ok": False, "robot_id": rid, "state": "offline", "error": "Robot is not connected through LAN SDK"})
                try:
                    result = worker_request_at(slot["base_url"], "/api/camera/start", method="POST", payload={"platform": "alphamini-web", "version": 1}, timeout=25)
                    return self._json(200 if result.get("ok") else 502, {**result, "robot_id": rid})
                except Exception as exc:
                    return self._json(502, {"ok": False, "robot_id": rid, "state": "adapter-pending", "stream_ready": False, "error": str(exc), "message": "Camera UI/API is ready; the robot media adapter still needs a live /startavatar session."})

            if path.startswith("/api/robots/") and path.endswith("/camera/stop"):
                rid = path.split("/")[3]
                robot = robots.get(rid)
                if not robot:
                    return self._json(404, {"ok": False, "error": "Robot not found"})
                slot = _slot_for_robot(rid, verify=False)
                if slot is None:
                    return self._json(200, {"ok": True, "robot_id": rid, "state": "stopped", "stream_ready": False})
                try:
                    result = worker_request_at(slot["base_url"], "/api/camera/stop", method="POST", payload={}, timeout=10)
                    return self._json(200, {**result, "robot_id": rid})
                except Exception:
                    return self._json(200, {"ok": True, "robot_id": rid, "state": "stopped", "stream_ready": False})

'''
if insert2 not in s:s=s.replace(needle2,insert2+needle2)
p.write_text(s,encoding="utf-8")
