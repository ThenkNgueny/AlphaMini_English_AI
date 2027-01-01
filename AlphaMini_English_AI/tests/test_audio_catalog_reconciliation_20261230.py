from pathlib import Path
import pytest
from unittest.mock import patch
from fastapi.testclient import TestClient
from src.audio_transcripts.library import catalog,verified_transcript,answer_request,Request
from src.audio_transcripts.verified_catalog import listing,open_track
from src.web.app import app
from src.web import routes_robot as robot

def test_review_sections_reconciled_all_classes_and_duplicate_metadata():
    for grade in range(1,13):
        rows=[e for e in catalog() if e["grade"]==grade and e["section_kind"]=="review"]
        assert {e["section_number"] for e in rows}=={1,2,3,4}
    assert sum(e["section_kind"]=="review" for e in catalog())==116
    for grade,number,track,volume,old in [(4,3,51,2,16),(5,3,51,2,16),(8,3,62,1,10),(8,4,80,1,12)]:
        found=listing(grade=grade,volume=volume,section_kind="review",section_number=number,track_no=track)
        assert found["total"]==1,found
        item=found["tracks"][0];d=open_track(item["track_id"])
        assert d["transcript"].lower().startswith("review ")
        assert answer_request(Request(grade,"review",number,track)).transcript==d["transcript"].strip()
        assert not listing(grade=grade,section_kind="unit",section_number=old,track_no=track)["total"]
        assert d["pdf_evidence"]["section_correction"]["not_track_or_transcript_verified"]
    d=listing(grade=8,section_kind="review",section_number=3,track_no=62)["tracks"][0]
    assert any(x["track_number"]==61 for x in d["duplicate_content_refs"])

def test_every_transcript_is_sent_verbatim_to_mocked_robot_and_missing_is_rejected():
    sent=[]
    def speak(rid,slot,text):
        sent.append(text);return {"tts_status":"sdk_ack_confirmed","tts_error":None}
    with patch.object(robot,"require_auth",return_value=None),patch.object(robot.s,"_education_id",return_value="fake-robot"),patch.object(robot.s,"_education_busy",return_value=False),patch.object(robot.s,"_slot_for_robot",return_value={"base_url":"http://127.0.0.1:8770"}),patch.object(robot,"_perform_education_tts",side_effect=speak),TestClient(app,base_url="http://127.0.0.1:8000") as c:
        expected=[];too_long=0
        for e in catalog():
            raw=" ".join(verified_transcript(e).split())
            d=c.post("/api/robot/robots/fake-robot/listening/speak-transcript",json={"track_id":e["id"]})
            if len(raw)>4800:
                too_long+=1;assert d.status_code==413
            else:
                assert d.status_code==200,(e["id"],d.text)
                assert d.json()["source_sha256"]==e["sha256"]
                expected.append(raw)
        assert sent==expected
        assert c.post("/api/robot/robots/fake-robot/listening/speak-transcript",json={"track_id":"missing"}).status_code==404
        print("TTS",len(sent),"length-limited",too_long)
