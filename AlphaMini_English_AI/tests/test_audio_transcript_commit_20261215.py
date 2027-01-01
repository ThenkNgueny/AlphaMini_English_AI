"""Audio TXT sourced from fetched main commit; source-only QA and speech."""

import json
import sqlite3
from pathlib import Path
from shutil import copyfile
import uuid
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from src.audio_transcripts import library as a
from src.robot.chat_presentation import speech_projection
from src.web.routes_robot import _speech_proof
from src.web.app import app
from src.web import db

EXAMPLE="Review 1 lớp 3 track 55"
EXAMPLE_TEXT="Hi, I'm Lucy. Hello, Lucy. I'm Mai."


def test_import_count_and_metadata_only():
    entries=a.catalog()
    assert len(entries)==1419
    assert {row["grade"] for row in entries}==set(range(1,13))
    assert all(row["audio_file"] is None for row in entries)
    assert all("text" not in row and "transcript" not in row for row in entries)
    assert sum(row["section_kind"]=="review" for row in entries)==116


@pytest.mark.parametrize("grade",[1,2,3,4,5,6,7,8,9,10,11,12])
def test_every_grade_has_sha_verified_text(grade):
    row=next(r for r in a.catalog() if r["grade"]==grade)
    text=a.verified_transcript(row)
    assert text and len(text.strip())>8


def test_single_review_qa_with_exact_source():
    req=a.parse_request("Cho nội dung bài nghe "+EXAMPLE)
    assert req==a.Request(3,"review",1,55)
    answer=a.answer_request(req)
    assert answer.intent=="GET_AUDIO_TRANSCRIPT"
    assert answer.error is None
    assert EXAMPLE_TEXT in answer.answer
    assert "chưa có MP3" not in answer.answer.lower() or "MP3" in answer.answer
    assert len(answer.sources)==1
    entry=answer.sources[0]
    assert entry["relative_path"]=="gs-03/Review 1/Track 55.txt"
    assert Path(entry["relative_path"]).name=="Track 55.txt"
    proof=a.evidence(entry)
    assert proof["object"]=="Track 55.txt"
    assert "transcript" not in proof["raw"]
    assert proof["raw"]["audio_file_available"] is False
    assert a.source_from_evidence([proof]) == answer.transcript


def test_list_tracks_without_guessing_a_single_text():
    req=a.parse_request("Các track bài nghe Review 1 lớp 3?")
    result=a.answer_request(req)
    assert result.intent=="AUDIO_TRANSCRIPT_SELECT_TRACK"
    assert result.transcript==""
    assert "Track 55" in result.answer
    assert len(result.sources)>1


def test_ambiguous_grade_or_scope_rejected():
    assert a.parse_request("bài nghe Review 1 lớp 2 lớp 3").grade is None
    assert a.parse_request("bài nghe Review 1 lớp 3",grade_scope=4).grade is None
    assert a.parse_request("bài nghe Review 1 lớp 3",grade_scope=3,unit_scope=2).grade is None
    assert a.parse_request("Unit 10 lớp 3 học từ vựng gì?") is None


def test_modified_txt_fails_closed(tmp_path,monkeypatch):
    entry=next(x for x in a.catalog() if x["relative_path"]=="gs-03/Review 1/Track 55.txt")
    altered=tmp_path/entry["relative_path"]
    altered.parent.mkdir(parents=True)
    altered.write_text("FAKE voice text",encoding="utf8")
    monkeypatch.setattr(a,"ROOT",tmp_path)
    with pytest.raises(ValueError,match="SHA-256|mismatch"):
        a.verified_transcript(entry)
    assert a.source_from_evidence([a.evidence(entry)]) is None
    assert a.answer_request(a.Request(3,"review",1,55)).error=="audio_transcript_integrity_error"


def test_verified_audio_uses_only_txt_in_robot_tts():
    answer=a.answer_request(a.parse_request("Đọc đoạn nghe "+EXAMPLE))
    proof=[a.evidence(entry) for entry in answer.sources]
    core={"intent":answer.intent,"error":None,
          "answer_text":answer.answer,"evidence":proof}
    shown,spoken,telemetry=speech_projection(core,"Đọc đoạn nghe "+EXAMPLE)
    # Learner-safe HTML normalizes CRLF from the immutable Windows TXT to
    # LF, without rewriting a single word of the verified source.
    assert shown==answer.answer.replace("\r\n","\n").replace("\r","\n")
    assert spoken.startswith("Review one.")
    assert EXAMPLE_TEXT in spoken
    assert "Nguồn:" not in spoken and "commit" not in spoken
    assert telemetry["speech_policy"]=="verified_audio_transcript_only"
    assert telemetry["language"]=="en"
    assert _speech_proof(spoken,telemetry)==telemetry["spoken_sha256"]


def test_forged_speech_proof_rejected():
    from fastapi import HTTPException
    from hashlib import sha256
    payload={"speech_available":True,"speech_policy":"verified_audio_transcript_only",
             "method":"source_verified_audio_transcript","source_commit":a.COMMIT,
             "language":"en","spoken_sha256":sha256(b"foo").hexdigest(),
             "transcript_sha256":sha256(b"fake").hexdigest()}
    with pytest.raises(HTTPException):
        _speech_proof("foo",payload)


@pytest.mark.parametrize("mode",["kb","rag","hybrid"])
def test_chat_http_reads_exact_review_txt_in_source_mode(mode):
    kb,rag={"kb":(True,False),"rag":(False,True),"hybrid":(True,True)}[mode]
    session="qa_audio_src_"+uuid.uuid4().hex
    try:
        with TestClient(app) as client:
            res=client.post("/api/chat",json={
                "question":"Cho nội dung bài nghe "+EXAMPLE,
                "session_id":session,"kb_enabled":kb,
                "rag_enabled":rag,"ollama_enabled":False,
                "grade_scope":3,
            })
            assert res.status_code==200,res.text[:350]
            body=res.json()
            assert body["intent"]=="GET_AUDIO_TRANSCRIPT"
            assert body["error"] is None
            assert EXAMPLE_TEXT in body["answer_text"]
            assert len(body["evidence"])==1
            assert body["evidence"][0]["object"]=="Track 55.txt"
            assert body["evidence"][0]["raw"]["source_type"]=="git_transcript_txt_not_pdf_verified"
            assert all("transcript" not in row for row in body["rows"])
            assert body["sparql_query"] is None
    finally:
        with sqlite3.connect(db.DEFAULT_DB_PATH,timeout=30) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("DELETE FROM chat_session WHERE id=?",(session,))
            conn.commit()


def test_web_chat_refuses_locked_unit_crossing_review():
    with TestClient(app) as client:
        res=client.post("/api/chat",json={
            "question":"Đọc bài nghe Review 1 lớp 3 Track 55",
            "kb_enabled":False,"rag_enabled":True,
            "grade_scope":3,"unit_scope":2,
        })
    assert res.status_code==200
    body=res.json()
    assert body["intent"]=="AUDIO_TRANSCRIPT_CLARIFY"
    assert not body["evidence"]


@pytest.mark.parametrize("mode,expect_content", [
    ("kb",False),("hybrid",True),("rag",True),
])
def test_missing_fuseki_reference_never_masquerades_as_kb(mode,expect_content):
    from src.web import chat_audio_transcripts_v1 as route
    kb,rag={"kb":(True,False),"hybrid":(True,True),
            "rag":(False,True)}[mode]
    session="qa_audio_graph_guard_"+uuid.uuid4().hex
    try:
        with patch.object(a,"verify_fuseki_reference",return_value=False) as graph:
            with TestClient(app) as client:
                result=client.post("/api/chat",json={
                    "question":"Cho nội dung bài nghe "+EXAMPLE,
                    "session_id":session,"kb_enabled":kb,
                    "rag_enabled":rag,"ollama_enabled":False,
                    "grade_scope":3,
                })
            assert result.status_code==200,result.text[:300]
            data=result.json()
            assert bool(EXAMPLE_TEXT in data["answer_text"])==expect_content
            assert bool(data["evidence"])==expect_content
            if mode=="kb":
                assert data["intent"]=="AUDIO_TRANSCRIPT_KB_REFERENCE_UNAVAILABLE"
                assert data["error"]=="audio_transcript_kb_reference_missing"
            elif mode=="hybrid":
                assert data["kb_telemetry"]["status"]=="metadata_graph_unavailable"
                assert data["intent"]=="GET_AUDIO_TRANSCRIPT"
            else:
                graph.assert_not_called()
                assert data["intent"]=="GET_AUDIO_TRANSCRIPT"
    finally:
        with sqlite3.connect(db.DEFAULT_DB_PATH,timeout=30) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("DELETE FROM chat_session WHERE id=?",(session,))
            conn.commit()
