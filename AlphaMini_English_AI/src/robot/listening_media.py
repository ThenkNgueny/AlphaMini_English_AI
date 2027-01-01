"""Scoped LAN delivery of a registered MP3 to one connected AlphaMini.
SDK acceptance or media fetch is not confirmation of acoustic playback.
"""
from __future__ import annotations
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import hashlib,ipaddress,json,re,secrets,shutil,subprocess,threading,time
from src.audio_transcripts.listening_tools import prepare_playback
from src.audio_transcripts.recording_catalog import open_recording
from .local_bilingual_tts import private_robot_address,_local_interface

_LOCK=threading.RLock()
_JOBS={}
MAX_BYTES=60_000_000
MAX_SECONDS=900

def _duration(path):
    exe=shutil.which("ffprobe")
    if not exe:raise RuntimeError("ffprobe is unavailable")
    p=subprocess.run([exe,"-v","error","-show_entries","format=duration","-of","json",str(path)],capture_output=True,check=True,timeout=12)
    duration=float(json.loads(p.stdout)["format"]["duration"])
    if not 0<duration<=MAX_SECONDS:raise ValueError("Track duration outside allowed range")
    return duration

@contextmanager
def device_media(data:bytes,bind_ip:str,robot_ip:str):
    token="/"+secrets.token_urlsafe(24)+".mp3"
    fetched=threading.Event()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_HEAD(self):self._serve(False)
        def do_GET(self):self._serve(True)
        def _serve(self,send_body):
            if self.client_address[0]!=robot_ip or self.path!=token:
                self.send_error(404);return
            start,end=0,len(data)-1
            value=self.headers.get("Range")
            if value:
                match=re.fullmatch(r"bytes=(\d+)-(\d*)",value)
                if not match:self.send_error(416);return
                start=int(match[1]);end=min(end,int(match[2])) if match[2] else end
                if start>end:self.send_error(416);return
            self.send_response(206 if value else 200)
            self.send_header("Content-Type","audio/mpeg")
            self.send_header("Content-Length",str(end-start+1))
            self.send_header("Accept-Ranges","bytes")
            self.send_header("Cache-Control","no-store")
            if value:self.send_header("Content-Range",f"bytes {start}-{end}/{len(data)}")
            self.end_headers()
            if send_body:
                try:
                    self.wfile.write(data[start:end+1]);self.wfile.flush();fetched.set()
                except (OSError,BrokenPipeError):pass
    server=ThreadingHTTPServer((bind_ip,0),Handler);server.daemon_threads=True
    t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
    try:yield f"http://{bind_ip}:{server.server_port}{token}",fetched
    finally:server.shutdown();server.server_close();t.join(timeout=2)

def _snapshot(job):
    return {k:v for k,v in job.items() if k not in ("cancel","thread")}

def status(rid):
    with _LOCK:
        return _snapshot(_JOBS[rid]) if rid in _JOBS else {"status":"idle","active":False}

def is_active(rid):
    with _LOCK:return bool(_JOBS.get(rid,{}).get("active"))

def cancel(rid):
    with _LOCK:
        j=_JOBS.get(rid)
        if not j or not j["active"]:return {"status":"idle","active":False}
        j["cancel"].set()
        return {"status":"stop_requested","active":True,"track_id":j["track_id"]}

def _reserve(rid,slot,track_id):
    if not private_robot_address(slot):return None,{"status":"blocked","message":"Robot chưa có địa chỉ LAN tin cậy.","active":False}
    descriptor=prepare_playback(track_id)
    if descriptor.get("status")!="ready":return None,{**descriptor,"active":False}
    with _LOCK:
        if _JOBS.get(rid,{}).get("active"):return None,{"status":"busy","message":"Robot đang phát bài nghe.","active":True}
        job={"status":"queued","active":True,"track_id":track_id,"label":descriptor["label"],"sent":False,
             "fetched":False,"acoustic_confirmed":False,"cancel":threading.Event()}
        _JOBS[rid]=job
        return job,_snapshot(job)

def _update(job,**fields):
    with _LOCK:job.update(fields)

def _run(job,slot,dispatch,outer_stop=None):
    def stopping():return job["cancel"].is_set() or (outer_stop is not None and outer_stop.is_set())
    def wait(seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if stopping():return True
            job["cancel"].wait(min(.2,max(0,end-time.monotonic())))
        return stopping()
    def stop_sdk():
        try:dispatch(slot["base_url"],"/api/audio/stop",method="POST",payload={},timeout=5)
        except Exception:pass
    sent=False
    try:
        desc=prepare_playback(job["track_id"])
        if desc.get("status")!="ready":raise ValueError("Audio is not verified")
        path=open_recording(job["track_id"])
        if path.stat().st_size>MAX_BYTES:raise ValueError("Track too large")
        data=path.read_bytes()
        if len(data)>MAX_BYTES or hashlib.sha256(data).hexdigest()!=desc["sha256"]:raise ValueError("Audio SHA mismatch")
        duration=_duration(path)
        robot_ip=private_robot_address(slot)
        if not robot_ip:raise ValueError("No private robot address")
        bind_ip=_local_interface(robot_ip)
        addr=ipaddress.ip_address(bind_ip)
        if not addr.is_private or addr.is_loopback or addr.is_unspecified:raise ValueError("No trusted LAN interface")
        if stopping():_update(job,status="stopped");return
        with device_media(data,bind_ip,robot_ip) as (url,fetched):
            _update(job,status="dispatching",duration_seconds=round(duration,2))
            result=dispatch(slot["base_url"],"/api/audio/play-url",method="POST",payload={"url":url,"volume":0.75},timeout=8)
            sent=bool(result.get("sent"))
            _update(job,sent=sent,status="command_sent" if sent else "send_failed")
            if not sent:return
            deadline=time.monotonic()+12
            while not fetched.is_set() and time.monotonic()<deadline:
                if wait(.15):stop_sdk();_update(job,status="stopped");return
            if not fetched.is_set():
                stop_sdk();_update(job,status="delivery_unconfirmed");return
            _update(job,fetched=True,status="media_fetched")
            if wait(duration+.6):
                stop_sdk();_update(job,status="stopped");return
            _update(job,status="delivery_unconfirmed")
    except Exception:
        if sent and stopping():stop_sdk()
        _update(job,status="delivery_unconfirmed" if sent else "failed",message="Không xác nhận được đường truyền âm thanh.")
    finally:
        _update(job,active=False)

def start(rid,slot,track_id,dispatch):
    job,out=_reserve(rid,slot,track_id)
    if job is None:return out
    t=threading.Thread(target=_run,args=(job,dict(slot),dispatch),daemon=True,name="alpmini-listening-"+rid[:24])
    job["thread"]=t;t.start()
    return out

def play_sync(rid,slot,track_id,dispatch,stop_event):
    job,out=_reserve(rid,slot,track_id)
    if job is None:return out
    _run(job,slot,dispatch,stop_event)
    return status(rid)
