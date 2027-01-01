"""Restored Git TXT source is independent of missing canonical PDF dataset."""
from pathlib import Path
from hashlib import sha256
import sqlite3
import uuid
import pytest
from fastapi.testclient import TestClient
from src.audio_transcripts import library as a
from src.audio_transcripts.verified_catalog import listing,open_track
from src.web.app import app
from src.web import db
from src.robot.chat_presentation import speech_projection

def test_full_snapshot_and_metadata():
    rows=a.catalog()
    assert len(rows)==1419
    assert set(r["grade"] for r in rows)==set(range(1,13))
    assert sum(r["section_kind"]=="review" for r in rows)==112
    assert all(r["audio_file"] is None for r in rows)
    assert len({r["id"] for r in rows})==1419
    result=listing()
    assert result["total"]==1419 and len(result["tracks"])==24
    assert not result["pdf_track_anchor_count"]
    assert listing(grade=3,volume=1)["total"]==0
    assert all("transcript" not in r for r in result["tracks"])

def test_scoped_lookup_and_integrity():
    q=a.parse_request("Đọc bài nghe Review 1 lớp 3 Track 55")
    assert q==a.Request(3,"review",1,55)
    row=a.matching(q)[0]
    response=open_track(row["id"])
    assert response["transcript"]==a.verified_transcript(row)
    assert not response["audio_available"]
    assert response["pdf_status"]=="UNVERIFIED_PDF_TRACK"
    ref=a.evidence(row)
    assert a.source_from_evidence([ref])==response["transcript"]
    ref["raw"]["sha256"]="fake"
    assert a.source_from_evidence([ref]) is None
    assert a.parse_request("bài nghe Review 1 lớp 3",grade_scope=4).grade is None
    assert a.parse_request("bài nghe Review 1 lớp 3",unit_scope=2).grade is None

def test_modified_local_text_fails_closed(tmp_path,monkeypatch):
    row=a.matching(a.Request(3,"review",1,55))[0]
    path=tmp_path/row["relative_path"]
    path.parent.mkdir(parents=True)
    path.write_text("Changed",encoding="utf8")
    monkeypatch.setattr(a,"ROOT",tmp_path)
    with pytest.raises(ValueError,match="SHA-256"): a.verified_transcript(row)

def test_live_code_route_transcript_rag_only():
    sid="audit_restored_transcript_"+uuid.uuid4().hex
    try:
        with TestClient(app) as client:
            res=client.post("/api/chat",json={"question":"Đọc bài nghe Review 1 lớp 3 Track 55",
                "session_id":sid,"grade_scope":3,"kb_enabled":False,"rag_enabled":True,"ollama_enabled":False})
        assert res.status_code==200,res.text[:250]
        data=res.json()
        assert data["intent"]=="GET_AUDIO_TRANSCRIPT",data["intent"]
        assert len(data["evidence"])==1
        row=a.matching(a.Request(3,"review",1,55))[0]
        assert data["answer_text"]==a.verified_transcript(row)
        assert data["evidence"][0]["raw"]["audio_file_available"] is False
        shown,spoken,telemetry=speech_projection(data)
        assert spoken==" ".join(a.verified_transcript(row).split())
        assert telemetry["speech_policy"]=="verified_audio_transcript_only"
    finally:
        with sqlite3.connect(db.DEFAULT_DB_PATH,timeout=20) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("DELETE FROM chat_session WHERE id=?",(sid,))
            conn.commit()
