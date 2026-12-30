"""Offline bilingual WAV and tightly scoped, ephemeral robot media transport.

No network synthesis; a LAN audio GET exposes only one generated answer to
the selected private robot IP. An accepted media dispatch is NOT playback ACK.
"""
from __future__ import annotations
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import hashlib, io, ipaddress, json, os, re, secrets, shutil, socket, subprocess, threading, time, wave

ROOT=Path(__file__).resolve().parents[2]
RENDER=Path(__file__).with_name("local_speech_render.mjs")
WINRT_RENDER=Path(__file__).with_name("local_speech_render_winrt.ps1")

def engine_path():
    configured=os.getenv("ALPHAMINI_ESPEAK_MODULE")
    paths=[Path(configured)] if configured else [
        ROOT/".runtime/robot/tts/espeak-ng.js",
        ROOT/".runtime/ipa-reference-espeak-20261221/package/espeak-ng.js",
    ]
    return next((p.resolve() for p in paths if p.is_file() and p.with_name("espeak-ng.data").is_file()),None)

def speech_plan(text, telemetry):
    """Validate exact ordered language plan; never infer from arbitrary client text."""
    text=" ".join(str(text or "").split())
    meta=telemetry or {}
    if not text or len(text)>900 or meta.get("spoken_sha256")!=hashlib.sha256(text.encode("utf8")).hexdigest():return None
    supplied=meta.get("speech_segments")
    if supplied is None:
        lang=meta.get("language")
        if lang not in {"vi","en"} or len(text)>320:return None
        return [{"language":lang,"text":text}]
    if (type(supplied) is not list or not 1<=len(supplied)<=24
        or any(type(s) is not dict or set(s)!={"text","language"} or s["language"] not in {"vi","en"}
               or not isinstance(s["text"],str) or not 1<=len(s["text"])<=320
               or " ".join(s["text"].split())!=s["text"] for s in supplied)
        or " ".join(s["text"] for s in supplied)!=text):return None
    digest=hashlib.sha256(json.dumps(supplied,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf8")).hexdigest()
    if digest!=meta.get("speech_segments_sha256"):return None
    return supplied

def _validate_wav(wav):
    with wave.open(io.BytesIO(wav),"rb") as f:
        if f.getnchannels()!=1 or f.getsampwidth()!=2 or f.getframerate() not in {16000,22050,24000,44100,48000} or f.getnframes()<=0:
            raise ValueError("Âm thanh không hợp lệ")
        duration=f.getnframes()/f.getframerate()
    if not 0<duration<=120 or len(wav)>12_000_000:raise ValueError("Lời đọc quá dài")
    return wav,duration

def _render_winrt(plan):
    shell=shutil.which("powershell.exe") or shutil.which("powershell")
    if os.name!="nt" or not shell or not WINRT_RENDER.is_file():raise RuntimeError("Windows speech unavailable")
    proc=subprocess.run([shell,"-NoProfile","-NonInteractive","-ExecutionPolicy","Bypass","-File",str(WINRT_RENDER)],
        input=json.dumps(plan,ensure_ascii=False).encode("utf8"),capture_output=True,check=True,timeout=40)
    return _validate_wav(proc.stdout)

def _render_espeak(plan):
    module=engine_path();node=shutil.which("node")
    if not module or not node:raise RuntimeError("Chưa có bộ giọng đọc ngoại tuyến")
    proc=subprocess.run([node,str(RENDER),str(module)],input=json.dumps(plan,ensure_ascii=False).encode("utf8"),
        capture_output=True,check=True,timeout=20)
    return _validate_wav(proc.stdout)

def render_wav(plan):
    if (not isinstance(plan,list) or not 1<=len(plan)<=24
        or any(not isinstance(s,dict) or s.get("language") not in {"vi","en"} or not isinstance(s.get("text"),str) or not 1<=len(s["text"])<=320 for s in plan)
        or sum(len(s["text"])+1 for s in plan)>924):raise ValueError("Lời đọc không hợp lệ")
    # Prefer the installed offline Windows An and English voices. eSpeak is
    # the portable fallback, not a claim of human-like pronunciation.
    try:return _render_winrt(plan)
    except (OSError,RuntimeError,ValueError,subprocess.SubprocessError):return _render_espeak(plan)

def private_robot_address(slot):
    # Reject external/loopback addresses. No LAN server for simulator slots.
    for address in (slot.get("address"),slot.get("ip")):
        try:ip=ipaddress.IPv4Address(str(address or ""))
        except ValueError:continue
        if any(ip in ipaddress.IPv4Network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","169.254.0.0/16")):return str(ip)
    return None

def _local_interface(robot):
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        sock.connect((robot,9))
        return sock.getsockname()[0]

@contextmanager
def _device_media(wav, bind_ip, robot_ip):
    token="/"+secrets.token_urlsafe(24)+".wav"
    fetched=threading.Event()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_HEAD(self):self._serve(False)
        def do_GET(self):self._serve(True)
        def _serve(self,body):
            if self.client_address[0]!=robot_ip or self.path!=token:
                self.send_error(404);return
            start,end=0,len(wav)-1
            value=self.headers.get("Range")
            if value:
                match=re.fullmatch(r"bytes=(\d+)-(\d*)",value)
                if not match:self.send_error(416);return
                start=int(match[1]);end=min(end,int(match[2])) if match[2] else end
                if start>end:self.send_error(416);return
            self.send_response(206 if value else 200)
            self.send_header("Content-Type","audio/wav")
            self.send_header("Content-Length",str(end-start+1))
            self.send_header("Accept-Ranges","bytes")
            self.send_header("Cache-Control","no-store")
            if value:self.send_header("Content-Range",f"bytes {start}-{end}/{len(wav)}")
            self.end_headers()
            if body:
                try:
                    self.wfile.write(wav[start:end+1]);self.wfile.flush()
                    fetched.set()
                except (BrokenPipeError,ConnectionResetError):pass
    server=ThreadingHTTPServer((bind_ip,0),Handler)
    server.daemon_threads=True
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:yield f"http://{bind_ip}:{server.server_port}{token}",fetched
    finally:server.shutdown();server.server_close();thread.join(timeout=2)

def deliver(slot,text,telemetry,stop_event,dispatch):
    """Return None when not applicable, otherwise an honest speech status.

    The existing SDK accepts URL playback but its no-ACK response cannot
    certify that the physical speaker finished. Never replay after dispatch.
    """
    if os.getenv("ALPHAMINI_LOCAL_TTS_LAN","1")=="0":return None
    robot=private_robot_address(slot);plan=speech_plan(text,telemetry)
    if not robot or not plan or not any(x["language"]=="vi" for x in plan):return None
    if stop_event.is_set():return "completion_unconfirmed"
    try:
        wav,duration=render_wav(plan)
        bind_ip=_local_interface(robot)
        if bind_ip=="0.0.0.0" or ipaddress.ip_address(bind_ip).is_loopback:return "completion_unconfirmed"
        with _device_media(wav,bind_ip,robot) as (url,fetched):
            if stop_event.is_set():return "completion_unconfirmed"
            status=dispatch(slot["base_url"],"/api/audio/play-url",method="POST",payload={"url":url,"volume":0.75},timeout=8)
            if not status.get("sent"):return "completion_unconfirmed"
            limit=time.monotonic()+12
            while not fetched.is_set() and time.monotonic()<limit:
                if stop_event.wait(.15):
                    try:dispatch(slot["base_url"],"/api/audio/stop",method="POST",payload={},timeout=5)
                    except Exception:pass
                    return "completion_unconfirmed"
            if not fetched.is_set():return "completion_unconfirmed"
            if stop_event.wait(duration+0.6):
                try:dispatch(slot["base_url"],"/api/audio/stop",method="POST",payload={},timeout=5)
                except Exception:pass
                return "completion_unconfirmed"
            return "delivery_unconfirmed"
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
        return "completion_unconfirmed"
