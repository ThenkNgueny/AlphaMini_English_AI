"""Offline waveform and device-restricted media, no physical robot."""
import hashlib,io,json,threading,wave
from urllib.request import Request,urlopen
from urllib.error import HTTPError
import pytest
from src.robot import local_bilingual_tts as t

def plan():
    return [{"language":"vi","text":"Chủ đề là thời khóa biểu."},
            {"language":"en","text":"What subjects do you have today?"}]

def signed(parts):
    text=" ".join(x["text"] for x in parts)
    return text,{"language":"mixed","speech_segments":parts,
        "spoken_sha256":hashlib.sha256(text.encode()).hexdigest(),
        "speech_segments_sha256":hashlib.sha256(json.dumps(parts,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()}

def test_real_local_voice_generates_pcm_in_both_languages():
    if not t.engine_path():pytest.skip("offline voice engine not installed")
    for segment in plan():
        data,seconds=t.render_wav([segment])
        assert seconds>0.3 and len(data)>1000
        with wave.open(io.BytesIO(data),"rb") as audio:
            assert audio.getframerate() in {16000,22050,24000,44100,48000} and audio.getnchannels()==1
            assert any(audio.readframes(audio.getnframes()))
    data,total=t.render_wav(plan())
    assert total>2 and data.startswith(b"RIFF")
    assert t.render_wav([plan()[0]])[0]!=t.render_wav([plan()[1]])[0]

def test_reject_tampered_segments_and_external_ip():
    parts=plan();text,meta=signed(parts)
    assert t.speech_plan(text,meta)==parts
    meta["speech_segments"][0]["language"]="en"
    assert t.speech_plan(text,meta) is None
    assert t.private_robot_address({"address":"8.8.8.8"}) is None
    assert t.private_robot_address({"address":"127.0.0.1"}) is None
    assert t.private_robot_address({"address":"192.168.1.4"})=="192.168.1.4"

def test_ephemeral_media_only_token_and_selected_device():
    data=b"abcdef"
    with t._device_media(data,"127.0.0.1","127.0.0.1") as (url,fetched):
        with pytest.raises(HTTPError) as exc:urlopen(url+"bad",timeout=2)
        assert exc.value.code==404 and not fetched.is_set()
        req=Request(url,headers={"Range":"bytes=1-3"})
        with urlopen(req,timeout=2) as r:
            assert r.status==206 and r.read()==b"bcd"
        assert fetched.wait(.2)
        with urlopen(url,timeout=2) as r:assert r.read()==data
    with t._device_media(data,"127.0.0.1","127.0.0.2") as (url,fetched):
        with pytest.raises(HTTPError) as exc:urlopen(url,timeout=2)
        assert exc.value.code==404 and not fetched.is_set()

def test_dispatch_is_never_playback_ack(monkeypatch):
    from contextlib import contextmanager
    text,meta=signed(plan());fetched=threading.Event();fetched.set();calls=[]
    monkeypatch.setattr(t,"render_wav",lambda _: (b"wav",.01))
    monkeypatch.setattr(t,"_local_interface",lambda _:"192.168.1.10")
    @contextmanager
    def media(*_):yield "http://192.168.1.10:8080/token.wav",fetched
    monkeypatch.setattr(t,"_device_media",media)
    def dispatch(base,path,**kw):
        calls.append((base,path,kw));return {"sent":True}
    assert t.deliver({"address":"192.168.1.4","base_url":"worker"},text,meta,threading.Event(),dispatch)=="delivery_unconfirmed"
    assert len(calls)==1 and calls[0][1]=="/api/audio/play-url"

def test_preview_audio_reads_saved_web_turn_only(tmp_path,monkeypatch):
    if not t.engine_path():pytest.skip("offline voice engine not installed")
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    from src.web import db,routes_robot
    from src.web.app import app
    from src.robot.vietnamese_reply import _signed_parts
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"speech.sqlite")
    monkeypatch.setattr(routes_robot.s,"start_runtime",lambda:None)
    monkeypatch.setattr(routes_robot,"require_education_access",lambda *a:None)
    monkeypatch.setattr(routes_robot.s,"_education_id",lambda rid:rid)
    fake=SimpleNamespace(sid="test",lock=threading.RLock())
    monkeypatch.setattr(routes_robot.s,"_education_session",lambda rid:fake)
    spoken,meta=_signed_parts({"answer_text":"test"},"test",plan(),
        method="vi_source_grounded_conversation",source="verified_core_learning_answer",
        policy="source_bound_conversation",source_count=1)
    def saved(e,mid):
        from fastapi import HTTPException
        if mid!=11:raise HTTPException(404)
        return spoken,meta
    monkeypatch.setattr(routes_robot,"_saved_assistant_speech",saved)
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",51123)) as client:
        ok=client.post("/api/robot/education/preview-audio",json={"robot_id":"web","message_id":11})
        assert ok.status_code==200 and ok.content.startswith(b"RIFF")
        assert ok.headers["cache-control"]=="no-store"
        assert client.post("/api/robot/education/preview-audio",json={"robot_id":"web","message_id":999}).status_code==404
        assert client.post("/api/robot/education/preview-audio",json={"robot_id":"physical","message_id":11}).status_code==409
