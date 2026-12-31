"""Source-bound item-local Track replay, independent of QA retrieval mode."""
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from src.web.app import app
from src.web import routes_robot as api
from src.robot import education_client
from src.audio_transcripts.verified_catalog import by_id
from src.audio_transcripts.library import verified_transcript

@pytest.mark.parametrize("mode",["kb","rag","hybrid"])
@pytest.mark.parametrize("question",["Các bài tập trang PDF 7 lớp 1 tập 1","Cho bài nghe Track 3 lớp 1 Unit 1"])
def test_inline_track(mode,question,monkeypatch):
    client=TestClient(app)
    e=education_client.Session(require_lesson_scope=True)
    monkeypatch.setattr(api.s,"_education_session",lambda _:e)
    monkeypatch.setattr(api.s,"_education_busy",lambda _:False)
    monkeypatch.setattr(api,"require_education_access",lambda *_:None)
    monkeypatch.setattr(api.s,"_slot_for_robot",lambda _:{"base_url":"http://worker"})
    def core(path,body=None,timeout=90):
        r=client.post(path,json=body) if body is not None else client.get(path)
        r.raise_for_status()
        return r.json()
    monkeypatch.setattr(education_client,"request",core)
    core("/api/robot/education/configure",dict(robot_id="web",grade_scope=1,unit_scope=1,kb_enabled=mode!="rag",rag_enabled=mode!="kb",ollama_enabled=False))
    response=core("/api/robot/education/chat",dict(robot_id="web",question=question,speak=False))
    assert not response.get("error"),response
    hist=core("/api/robot/education/history?robot_id=web")
    m=next(m for m in reversed(hist["messages"]) if m["role"]=="assistant")
    tracks=m.get("listening_replay_tracks")
    assert tracks and len(tracks)==1 and tracks[0]["track_number"]==3,(mode,question,m)
    track=tracks[0]
    assert track["direct"]==question.startswith("Cho bài nghe")
    body=dict(robot_id="web",session_id=hist["session_id"],message_id=m["id"],track_id=track["track_id"])
    out=core("/api/robot/education/preview-track",body)
    expected=" ".join(verified_transcript(by_id(track["track_id"])).split())
    assert out["spoken_text"]==expected and out["delivery"]=="browser_simulation_only"
    assert client.post("/api/robot/education/preview-track",json={**body,"track_id":"invalid"}).status_code==404
    assert client.post("/api/robot/education/preview-track",json={**body,"session_id":"stale"}).status_code==409
    # Test waveform via the selected Track, not a previous QA answer.
    if mode=="kb":
        wav=client.post("/api/robot/education/preview-track-audio",json=body)
        assert wav.status_code==200 and wav.content[:4]==b"RIFF",wav.text[:100] if wav.status_code!=200 else ""
    monkeypatch.setattr(api.s,"_education_id",lambda rid:rid)
    called=[]
    monkeypatch.setattr(api,"_perform_verified_tts",lambda rid,slot,text,telemetry:called.append(text) or {"tts_status":"sdk_ack_confirmed","tts_error":None})
    result=core("/api/robot/education/speak-track",{**body,"robot_id":"robot-test"})
    assert result["spoken_text"]==expected and called==[expected]
    assert core("/api/robot/education/history?robot_id=web")==hist

def test_long_track_audio_batches_preserve_complete_text(monkeypatch):
    import io,wave,threading
    from types import SimpleNamespace
    from src.audio_transcripts.library import catalog,COMMIT,verified_transcript
    from src.robot import local_bilingual_tts
    entry=max(catalog(),key=lambda e:len(verified_transcript(e)))
    expected=" ".join(verified_transcript(entry).split())
    assert len(expected)>900
    raw={**entry,"source_type":"git_transcript_txt_not_pdf_verified","source_commit":COMMIT}
    title=f"**Bản TXT bài nghe — Lớp {entry['grade']} — Track {entry['track_number']}**"
    saved={"id":1,"role":"assistant","content":title+"\n"+expected,
           "meta":{"intent":"GET_AUDIO_TRANSCRIPT","grade_scope":entry["grade"],"evidence":[{"subject":entry["id"],"raw":raw}]}}
    e=SimpleNamespace(sid="long-track",lock=threading.RLock(),history=lambda:{"session_id":"long-track","messages":[saved]})
    monkeypatch.setattr(api,"require_education_access",lambda *_:None)
    monkeypatch.setattr(api.s,"_education_session",lambda _:e)
    batches=[]
    def render(plan):
        batches.extend(x["text"] for x in plan)
        assert all(x["language"]=="en" and len(x["text"])<=320 for x in plan)
        buf=io.BytesIO()
        with wave.open(buf,"wb") as f:
            f.setnchannels(1);f.setsampwidth(2);f.setframerate(16000);f.writeframes(b"\x00\x00"*160)
        return buf.getvalue(),.01
    monkeypatch.setattr(local_bilingual_tts,"render_wav",render)
    r=TestClient(app).post("/api/robot/education/preview-track-audio",json=dict(robot_id="web",session_id=e.sid,message_id=1,track_id=entry["id"]))
    assert r.status_code==200,r.text[:200] if r.status_code!=200 else ""
    assert " ".join(batches)==expected and len(batches)>3
    with wave.open(io.BytesIO(r.content),"rb") as wav:assert wav.getnframes()>160
