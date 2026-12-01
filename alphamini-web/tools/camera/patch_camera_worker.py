from pathlib import Path
p=Path(r"D:\KB\english-robot-rag\alphamini-web\backend\workers\windows_alpha_worker.py")
s=p.read_text(encoding="utf-8")
needle='        if path == "/api/language":\n'
insert='''        if path == "/api/camera/start":
            length = int(self.headers.get("Content-Length", 0))
            if length:
                self.rfile.read(length)
            with lock:
                connected = bool(state.get("connected"))
            if not connected:
                return self.send_json(409, {"ok": False, "state": "offline", "stream_ready": False, "error": "Robot is not connected"})
            return self.send_json(501, {
                "ok": False,
                "state": "adapter-pending",
                "stream_ready": False,
                "transport": "agora-room",
                "request_command": 109,
                "response_command": 1109,
                "message": "Live camera UI is ready. Runtime /startavatar media adapter is not resolved yet.",
            })
        if path == "/api/camera/stop":
            length = int(self.headers.get("Content-Length", 0))
            if length:
                self.rfile.read(length)
            return self.send_json(200, {"ok": True, "state": "stopped", "stream_ready": False})
'''
if insert not in s:s=s.replace(needle,insert+needle)
p.write_text(s,encoding="utf-8")
