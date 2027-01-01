import hashlib
import threading
import urllib.request
from contextlib import contextmanager
from pathlib import Path
import pytest
from src.audio_transcripts import listening_tools as lt
from src.robot import listening_media as media

def entry(i=14,grade=8,unit=3):
    return {"id":f"gs-{grade:02d}-unit-{unit}-track-{i}","grade":grade,"section_kind":"unit","section_number":unit,"track_number":i,"sha256":"a"*64}

@pytest.fixture
def catalog_fixture(monkeypatch,tmp_path):
    arr=[entry(14),entry(15),entry(14,8,4)]
    p=tmp_path/"test.mp3";p.write_bytes(b"ID3demo")
    mapping={a["id"]:a for a in arr};available={arr[0]["id"]};h=hashlib.sha256(p.read_bytes()).hexdigest()
    def get(t):return mapping[t]
    def info(e,records=None):
        return {"sha256":h,"path":p} if e["id"] in available else None
    def open_rec(t):
        if t not in available:raise KeyError(t)
        return p
    monkeypatch.setattr(lt,"catalog",lambda:arr)
    monkeypatch.setattr(lt,"_load",lambda:{})
    monkeypatch.setattr(lt,"entry_by_id",get)
    monkeypatch.setattr(lt,"info",info)
    monkeypatch.setattr(lt,"open_recording",open_rec)
    monkeypatch.setattr(lt,"verified_transcript",lambda e:"Page 28 Lesson 2 Activity 4")
    return arr

def test_exact_playback_and_missing(catalog_fixture):
    ready=lt.resolve_text("Phát bài nghe lớp 8 Unit 3 Track 14")
    assert ready["status"]=="ready" and ready["track_id"]=="gs-08-unit-3-track-14"
    assert ready["preview_url"]=="/api/robot/listening/preview/gs-08-unit-3-track-14"
    assert lt.resolve_text("Phát bài nghe lớp 8 Unit 3 Track 15")["status"]=="no_mp3"
    assert lt.resolve_text("Nội dung bài nghe lớp 8 Unit 3 Track 14") is None
    assert lt.resolve_text("Play track fourteen grade eight unit three")["status"]=="ready"

def test_never_guess(catalog_fixture):
    assert lt.resolve_text("Phát lớp 8 Unit 3 Track 14",grade_scope=7)["status"]=="clarify"
    assert lt.resolve_text("Phát lớp 8 Unit 3 Track 14",unit_scope=4)["status"]=="clarify"
    assert lt.resolve_text("Phát bài nghe lớp 8 Unit 3")["status"]=="clarify"
    assert lt.resolve_text("Phát Track 14 lớp 8")["status"]=="clarify"
    assert lt.prepare_playback("../../secret")["status"]=="not_found"

def test_descriptor_does_not_trust_url(catalog_fixture):
    d=lt.prepare_playback("gs-08-unit-3-track-14")
    assert lt.checked_descriptor({**d,"preview_url":"http://evil.invalid"})["preview_url"].startswith("/api/robot/listening/preview/")
    assert lt.checked_descriptor({**d,"sha256":"bad"}) is None

def test_media_range_token_peer():
    raw=b"ID3abcdef"
    with media.device_media(raw,"127.0.0.1","127.0.0.1") as (url,fetched):
        with urllib.request.urlopen(urllib.request.Request(url,headers={"Range":"bytes=0-2"})) as response:
            assert response.status==206 and response.read()==raw[:3]
        assert fetched.wait(1)
        with pytest.raises(urllib.error.HTTPError) as e:urllib.request.urlopen(url+"wrong")
        assert e.value.code==404
    with media.device_media(raw,"127.0.0.1","192.168.1.99") as (url,fetched):
        with pytest.raises(urllib.error.HTTPError) as e:urllib.request.urlopen(url)
        assert e.value.code==404 and not fetched.is_set()

def test_robot_delivery_never_claims_acoustic(monkeypatch,tmp_path):
    p=tmp_path/"t.mp3";p.write_bytes(b"ID3test");sha=hashlib.sha256(p.read_bytes()).hexdigest()
    monkeypatch.setattr(media,"prepare_playback",lambda t:{"status":"ready","sha256":sha,"label":"Track 14"})
    monkeypatch.setattr(media,"open_recording",lambda t:p)
    monkeypatch.setattr(media,"_duration",lambda p:.01)
    monkeypatch.setattr(media,"private_robot_address",lambda slot:"192.168.1.99")
    monkeypatch.setattr(media,"_local_interface",lambda ip:"192.168.1.25")
    @contextmanager
    def fake(data,bind_ip,robot_ip):
        assert data==p.read_bytes() and robot_ip=="192.168.1.99"
        e=threading.Event();e.set();yield "http://192.168.1.25:1234/abcd.mp3",e
    monkeypatch.setattr(media,"device_media",fake)
    calls=[]
    def dispatch(base,path,**kw):calls.append((path,kw));return {"sent":True}
    r=media.play_sync("test",{"base_url":"http://127.0.0.1:7777"},"gs-08-unit-3-track-14",dispatch,threading.Event())
    assert r["sent"] and r["fetched"] and r["status"]=="delivery_unconfirmed" and not r["acoustic_confirmed"] and not r["active"]
    assert len(calls)==1 and calls[0][0]=="/api/audio/play-url"

def test_no_robot_no_send(monkeypatch):
    monkeypatch.setattr(media,"private_robot_address",lambda slot:None)
    out=media.start("not_connected",{},"bad",lambda *_a,**_kw:pytest.fail("dispatched"))
    assert out["status"]=="blocked"

def test_listening_unit_without_pdf_dataset(monkeypatch, tmp_path):
    from src.robot import learning_scope as ls
    from src.robot.education_client import normalize_scope
    from src.audio_transcripts import library
    from src.rag.kb_adapter import KBDataReader
    def missing(*args, **kwargs):
        raise FileNotFoundError("Dataset absent")
    monkeypatch.setattr(KBDataReader, "registered_source", missing)
    monkeypatch.setattr(library, "catalog", lambda: [
        entry(14, 8, 3), entry(15, 8, 3), entry(20, 8, 4)])
    monkeypatch.setattr(library, "verified_transcript", lambda e: "verified")
    assert normalize_scope({"grade_scope":8,"unit_scope":3})["unit_scope"]==3
    assert ls.registered_units(8)[0]["source"]=="verified_listening_catalog"
    assert ls._unit_pdf_ranges(8,3)==()
    assert not ls.evidence_matches_unit({"evidence":[{"raw":{"pdf_page":8,"volume":1,"graph":"fake"}}]},3,grade=8)
    with pytest.raises(ValueError):
        normalize_scope({"grade_scope":8,"unit_scope":29})
