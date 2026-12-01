from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\workers\windows_alpha_worker.py')
bak=p.with_name('windows_alpha_worker.pre-multilingual-asr.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')
if 'import base64\n' not in s:
    s=s.replace('import asyncio\n','import asyncio\nimport base64\n',1)
if 'from urllib.request import Request, urlopen\n' not in s:
    s=s.replace('from urllib.parse import urlparse\n','from urllib.parse import urlparse\nfrom urllib.error import HTTPError, URLError\nfrom urllib.request import Request, urlopen\n',1)
anchor='AUTO_CONNECT_INTERVAL = max(1.0, float(os.getenv("ALPHA_AUTO_CONNECT_INTERVAL", "4")))\n'
if 'MULTILINGUAL_ASR_URL' not in s:
    add='''MULTILINGUAL_ASR_URL = os.getenv("ALPHA_MULTILINGUAL_ASR_URL", "http://127.0.0.1:8798").rstrip("/")\nALPHA_PC_LAN_IP = os.getenv("ALPHA_PC_LAN_IP", "").strip()\nMULTILINGUAL_ASR_ENABLED = os.getenv("ALPHA_MULTILINGUAL_ASR_ENABLED", "true").lower() == "true"\nMULTILINGUAL_ASR_PROMPT = os.getenv(\n    "ALPHA_MULTILINGUAL_ASR_PROMPT",\n    "Dong Nai City, Đồng Nai, Biên Hòa, DNTU, Dong Nai Technology University, Vietnam, Việt Nam",\n).strip()[:800]\n'''
    if anchor not in s: raise SystemExit('config anchor missing')
    s=s.replace(anchor,anchor+add,1)
insert_at=s.index('\n\ndef stop_robot_speech_recognition', s.index('def record_robot_audio_probe'))
if 'def recognise_robot_speech_multilingual' not in s:
    helper=r"""


def _asr_service_json(path: str, method: str = "GET", payload: dict | None = None, timeout: float = 5.0) -> dict:
    body = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8") if method != "GET" else None
    req = Request(
        MULTILINGUAL_ASR_URL + path,
        data=body,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    with urlopen(req, timeout=timeout) as response:
        return json.loads(response.read() or b"{}")


def _robot_shell_direct(address: str, command: str, timeout: float = 20.0) -> str:
    from mini import pkg_tool
    from mini.dns.dns_browser import WiFiDevice
    device = WiFiDevice(name="Alpha Mini", address=address, port=8801, s_type="", server="")
    message = pkg_tool._build_run_py_pkg_msg(command, False)
    return str(run(pkg_tool._send_msg0(message, device), timeout=timeout) or "")


def _push_robot_pcm_to_asr(address: str, file_id: str, token: str) -> None:
    if not ALPHA_PC_LAN_IP:
        raise RuntimeError("ALPHA_PC_LAN_IP is not configured")
    path = f"/sdcard/customize/music/{file_id}.pcm"
    ingest_url = f"http://{ALPHA_PC_LAN_IP}:8798/ingest/{token}"
    robot_script = f'''import os, urllib.request
path = {path!r}
url = {ingest_url!r}
try:
    with open(path, "rb") as f:
        data = f.read()
    req = urllib.request.Request(url, data=data, headers={{"Content-Type":"application/octet-stream"}}, method="POST")
    urllib.request.urlopen(req, timeout=15).read()
finally:
    try:
        os.remove(path)
    except Exception:
        pass
'''
    encoded = base64.b64encode(robot_script.encode("utf-8")).decode("ascii")
    command = f'python -c "import base64;exec(base64.b64decode(\'{encoded}\'))"'
    _robot_shell_direct(address, command, timeout=25.0)


def recognise_robot_speech_multilingual(time_limit_ms: int = 5000, initial_prompt: str = "") -> dict:
    if not MULTILINGUAL_ASR_ENABLED:
        return {"ok": False, "available": False, "captured": False, "error": "multilingual ASR disabled"}
    device = _require_connected_robot()
    address = str(device.get("address") or "").strip()
    if not address:
        return {"ok": False, "available": False, "captured": False, "error": "robot address unavailable"}
    if not ALPHA_PC_LAN_IP:
        return {"ok": False, "available": False, "captured": False, "error": "PC LAN IP unavailable"}
    time_limit_ms = max(2500, min(int(time_limit_ms), 8000))
    prompt = str(initial_prompt or MULTILINGUAL_ASR_PROMPT)[:800]
    started = time.monotonic()
    try:
        prepared = _asr_service_json(
            "/prepare",
            method="POST",
            payload={"expected_ip": address, "initial_prompt": prompt},
            timeout=3.0,
        )
        token = str(prepared.get("token") or "")
        if not prepared.get("ok") or not token:
            return {"ok": False, "available": False, "captured": False, "error": prepared.get("error") or "ASR prepare failed"}
    except Exception as exc:
        return {"ok": False, "available": False, "captured": False, "error": f"ASR service unavailable: {exc}"}
    recorded = record_robot_audio_probe(time_limit_ms)
    file_id = str(recorded.get("id") or "")
    if not recorded.get("ok") or not file_id:
        return {"ok": False, "available": True, "captured": False, "error": recorded.get("error") or "robot recording failed"}
    try:
        _push_robot_pcm_to_asr(address, file_id, token)
    except Exception as exc:
        return {
            "ok": False, "available": True, "captured": True,
            "record_id": file_id, "error": f"audio upload failed: {exc}",
        }
    deadline = time.monotonic() + 10.0
    result = {}
    while time.monotonic() < deadline:
        try:
            result = _asr_service_json(f"/result/{token}", timeout=2.0)
        except Exception as exc:
            result = {"status": "error", "error": str(exc)}
        status = str(result.get("status") or "")
        if status in {"done", "error"}:
            break
        time.sleep(0.1)
    text = str(result.get("text") or "").strip()
    ok = str(result.get("status") or "") == "done"
    output = {
        "ok": ok, "available": True, "captured": True,
        "text": text, "source": "faster-whisper",
        "language": result.get("language") or "",
        "language_probability": result.get("language_probability") or 0.0,
        "transcribe_seconds": result.get("transcribe_seconds") or 0.0,
        "audio_bytes": result.get("audio_bytes") or 0,
        "record_id": file_id,
        "record_seconds": recorded.get("wall_elapsed") or 0.0,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "error": result.get("error"),
    }
    log.info(
        "Multilingual ASR address=%s lang=%s text=%r elapsed=%.2fs",
        address, output["language"], text, output["elapsed_seconds"],
    )
    return output
"""
    s=s[:insert_at]+helper+s[insert_at:]
endpoint='''        if path == "/api/speech/recognise":\n'''
if 'if path == "/api/speech/recognise-multilingual":' not in s:
    block=r'''        if path == "/api/speech/recognise-multilingual":
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            try:
                limit = int(data.get("time_limit_ms", 5000))
            except (TypeError, ValueError):
                return self.send_json(400, {"ok": False, "error": "invalid time_limit_ms"})
            prompt = str(data.get("initial_prompt") or "")[:800]
            try:
                result = recognise_robot_speech_multilingual(limit, initial_prompt=prompt)
                if not result.get("available") and not result.get("captured"):
                    return self.send_json(503, result)
                return self.send_json(200, result)
            except Exception as exc:
                return self.send_json(500, {"ok": False, "captured": False, "error": str(exc)})

'''
    if endpoint not in s: raise SystemExit('speech endpoint marker missing')
    s=s.replace(endpoint,block+endpoint,1)
p.write_text(s,encoding='utf-8')
print('MULTILINGUAL_WORKER_PATCHED')
print('BACKUP',bak)
