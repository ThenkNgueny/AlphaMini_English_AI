"""Acceptance tests: transcript source provenance, Fuseki index, UI and robot TTS.

These tests NEVER connect to or send a command to real Alpha Mini hardware.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from src.audio_transcripts.library import (
    COMMIT, catalog, evidence,verified_transcript,
    source_from_evidence,
)
from src.audio_transcripts.verified_catalog import (
    SUPPORTED_ANCHORS, by_id, listing, open_track,provenance,
)
from src.rag.kb_adapter import KBDataReader
from src.web.app import app
from src.web import routes_robot as robot


def _entry(grade,kind,number,track):
    return next(e for e in catalog() if
                e["grade"]==grade and e["section_kind"]==kind
                and e["section_number"]==number and e["track_number"]==track)


def test_all_txt_catalogued_and_truthful_source_counts():
    entries=catalog()
    assert len(entries)==1419
    all_items=listing()
    assert all_items["total"]==1419
    assert all_items["pdf_track_anchor_count"]==299
    assert all_items["pdf_source_alignment_count"]==632
    assert len(all_items["tracks"])==24
    assert all(not x["audio_available"] for x in all_items["tracks"])


def test_review_track_pdf_anchored_to_actual_sourceblocks():
    entry=_entry(3,"review",1,55)
    proof=provenance(entry)
    assert proof["status"]=="PDF_TRACK_AND_SECTION_ANCHORED"
    assert proof["volume"]==1 and proof["pdf_page"]==40
    reader=KBDataReader()
    src=reader.registered_source(3,1)
    assert proof["source_sha256"]==src.source_sha256
    page=next(p for p in reader._dataset(src)["pages"] if p["page_number"]==40)
    blocks={row["block_id"]:row["normalized_text"] for row in page["blocks"]}
    assert blocks[proof["source_block_id"]].strip().casefold()=="track"
    assert blocks[proof["source_number_block_id"]].strip()=="55"
    assert proof["audio_binary_verified"] is False
    assert proof["transcript_content_verified"] is False
    transcript=open_track(entry["id"])
    assert "Hi, I'm Lucy" in transcript["transcript"]
    assert transcript["audio_available"] is False
    assert transcript["pdf_evidence"]["pdf_page"]==40
    ref=evidence(entry)
    assert ref["raw"]["source_block_id"]==proof["source_block_id"]
    assert source_from_evidence([ref])==transcript["transcript"].strip()


def test_activity_matches_are_not_falsely_certified_track():
    entry=_entry(7,"unit",1,2)
    proof=provenance(entry)
    assert proof["status"]=="PDF_ACTIVITY_TEXT_ALIGNED_TRACK_UNVERIFIED"
    assert proof["volume"]==1
    assert proof["pdf_page"]==10
    assert proof["spoken_page_number"]==8
    assert proof["spoken_page_equals_pdf_page"] is False
    assert not proof["audio_binary_verified"]
    data=listing(grade=7,section_kind="unit",section_number=1,track_no=2)
    assert data["total"]==1
    assert data["tracks"][0]["pdf_status"]==proof["status"]
    assert data["tracks"][0]["source_block_id"]==proof["source_block_id"]


def test_unknown_or_ambiguous_provenance_has_no_forged_pdf_page():
    unverified=next(e for e in catalog() if
                    provenance(e)["status"] in ("UNVERIFIED_PDF_TRACK","AMBIGUOUS_PDF_TRACK"))
    state=provenance(unverified)
    assert "pdf_page" not in state
    assert "source_block_id" not in state
    row=listing(grade=unverified["grade"],section_kind=unverified["section_kind"],
                section_number=unverified["section_number"],
                track_no=unverified["track_number"])["tracks"]
    assert row and row[0]["pdf_page"] is None
    assert row[0]["source_block_id"] is None
    assert evidence(unverified)["raw"]["pdf_verification_status"]==state["status"]
    assert "pdf_page" not in evidence(unverified)["raw"]


@pytest.mark.parametrize("grade",[1,2,3,4,5,6,7,8,9,10,11,12])
def test_every_grade_has_integrity_checked_local_txt(grade):
    entry=next(e for e in catalog() if e["grade"]==grade)
    text=verified_transcript(entry)
    assert text.strip()
    assert len(text.encode("utf8"))>30
    assert len(entry["sha256"])==64


def test_catalog_volume_filter_does_not_guess_missing_volume():
    chosen=listing(grade=3,section_kind="review",section_number=1,volume=1)
    assert chosen["total"]>=1
    assert all(x["volume"]==1 for x in chosen["tracks"])
    assert listing(grade=3,section_kind="review",section_number=1,
                   volume=2)["total"]==0


def test_navigation_page_limits_validated():
    for kwargs in ({"grade":13},{"volume":3},{"section_kind":"fake"},
                   {"page_size":0},{"page":-1},{"track_no":-2}):
        with pytest.raises(ValueError):
            listing(**kwargs)
    assert listing(page=2,page_size=24)["tracks"]
    assert listing(grade=3,section_kind="review",section_number=1,
                   track_no=55)["tracks"][0]["track_number"]==55


def test_fuseki_publication_only_metadata_no_txt():
    from scripts.publish_audio_transcript_index_v1 import AM,build
    from rdflib import RDF
    graph=build()
    assert sum(1 for _ in graph.subjects(RDF.type,AM.TranscriptReference))==1419
    assert len(graph)==21592
    forbidden={"transcriptText","spokenText","audioData","binary","content"}
    assert all(str(pred).split("#")[-1] not in forbidden for _,pred,_ in graph)
    # Source text is never loaded into Literal values, only filenames, paths,
    # source SHA and status.
    assert max(len(str(obj)) for _,_,obj in graph)<210


def test_local_api_requires_access_control():
    with TestClient(app) as client:
        result=client.get("/api/robot/listening/transcripts?grade=3")
    assert result.status_code in (401,403)


def _client():
    return TestClient(app,base_url="http://127.0.0.1:8000")


def test_list_and_open_transcript_http_and_unknown_rejected():
    with patch.object(robot,"require_auth",return_value=None):
        with _client() as client:
            res=client.get("/api/robot/listening/transcripts",
                           params={"grade":3,"section_kind":"review",
                                   "section_number":1,"page_size":12})
            assert res.status_code==200,res.text[:300]
            data=res.json()
            assert data["total"]>=2
            assert data["tracks"][0]["audio_available"] is False
            selected=next(x for x in data["tracks"] if x["track_number"]==55)
            res=client.get("/api/robot/listening/transcripts/"+selected["track_id"])
            assert res.status_code==200,res.text[:300]
            result=res.json()
            assert "Hi, I'm Lucy" in result["transcript"]
            assert result["pdf_evidence"]["volume"]==1
            assert result["pdf_evidence"]["pdf_page"]==40
            no=client.get("/api/robot/listening/transcripts/unknown")
            assert no.status_code==404


def test_robot_tts_never_connects_or_speaks_when_no_robot_connected():
    entry=_entry(3,"review",1,55)
    with patch.object(robot,"require_auth",return_value=None), \
         patch.object(robot.s,"_education_id",return_value="web"), \
         patch.object(robot,"_perform_education_tts") as tts:
        with _client() as client:
            res=client.post("/api/robot/robots/web/listening/speak-transcript",
                            json={"track_id":entry["id"]})
    assert res.status_code==409
    tts.assert_not_called()


def test_robot_tts_uses_exact_local_txt_not_client_payload():
    entry=_entry(3,"review",1,55)
    with patch.object(robot,"require_auth",return_value=None), \
         patch.object(robot.s,"_education_id",return_value="fake-robot"), \
         patch.object(robot.s,"_education_busy",return_value=False), \
         patch.object(robot.s,"_slot_for_robot",
                      return_value={"base_url":"http://127.0.0.1:8770"}), \
         patch.object(robot,"_perform_education_tts",
                      return_value={"tts_status":"sdk_ack_confirmed","tts_error":None}) as tts:
        with _client() as client:
            res=client.post("/api/robot/robots/fake-robot/listening/speak-transcript",
                            json={"track_id":entry["id"]})
            missing=client.post("/api/robot/robots/fake-robot/listening/speak-transcript",
                                json={"track_id":"does-not-exist"})
    assert res.status_code==200,res.text[:300]
    assert missing.status_code==404
    call=tts.call_args
    assert call.args[0]=="fake-robot"
    assert call.args[2]==" ".join(verified_transcript(entry).split())
    assert res.json()["source_sha256"]==entry["sha256"]


def test_ui_template_has_track_filters_browser_tts_and_robot_control():
    html=Path("src/web/templates/robot_listening.html").read_text("utf8")
    js=Path("src/web/static/js/robot-listening-transcripts.js").read_text("utf8")
    for name in ("txtGrade","txtVolume","txtKind","txtSection",
                 "txtTrack","txtRows","txtBrowserSpeak","txtRobotSpeak"):
        assert f'id="{name}"' in html
        assert name in js
    assert "/listening/transcripts" in js
    assert "SpeechSynthesisUtterance" in js
    assert "/listening/speak-transcript" in js
    assert "MP3" in html and "TXT" in html

