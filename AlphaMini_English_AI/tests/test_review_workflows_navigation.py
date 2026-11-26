"""Read-only review navigation must not mutate approvals or skip source checks."""
from __future__ import annotations

import csv
import json

import pytest

from scripts import semantic_review_session_v3 as semantic
from scripts import review_qa_gold_v3 as qa


def _queue(tmp_path, kind):
    path=tmp_path/"reviews.csv"
    rows=[]
    for i,status in enumerate(("PENDING","APPROVED","PENDING")):
        rows.append({
            "source_sha256":"a"*64,
            "dataset_id":"ds-"+("a"*16),
            "first_block_id":"block-first",
            "block_id":f"block-{i}",
            "candidate_key":f"word-{i}",
            "evidence_id":f"evidence-{i}",
            "original_decision":"UNKNOWN",
            "page":"12","page_number":"12",
            "first_page_number":"4",
            "form":f"form-{i}",
            "first_source_text":"exact first text",
            "second_source_text":"exact second text",
            "review_status":status
        })
    with path.open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    return path


@pytest.mark.parametrize("kind",["identity","word-sense"])
def test_semantic_next_is_read_only_and_filters_approved(tmp_path,kind):
    path=_queue(tmp_path,kind)
    before=path.read_bytes()
    result=semantic.next_items(kind,path,limit=1,offset=1)
    assert result["total_pending"]==2
    assert result["returned"]==1
    assert result["items"][0]["review_status"]=="PENDING"
    assert result["review_status_changed"] is False
    assert path.read_bytes()==before


def test_semantic_pagination_rejects_invalid_values(tmp_path):
    path=_queue(tmp_path,"identity")
    for kwargs in ({"offset":-1},{"limit":0},{"limit":21}):
        with pytest.raises(ValueError):
            semantic.next_items("identity",path,**kwargs)


def test_qa_next_is_read_only(tmp_path):
    path=tmp_path/"qa.json"
    original={
        "status":"DRAFT_NOT_GOLD_DO_NOT_ACCEPT",
        "cases":[
            {"id":"g1","question":"Question1","source_sha256":"b"*64,
             "review_status":"PENDING","grade":1,"volume":1,"page":5,
             "source_block_ids":["block-1"],"expected_text":["text"]},
            {"id":"g2","question":"Question2","source_sha256":"b"*64,
             "review_status":"APPROVED","grade":1,"volume":1,"page":6},
            {"id":"g3","question":"Question3","source_sha256":"b"*64,
             "review_status":"PENDING","grade":1,"volume":1,"page":7}
        ]}
    path.write_text(json.dumps(original),encoding="utf-8")
    before=path.read_bytes()
    result=qa.next_items(path,offset=1,limit=1)
    assert result["total_pending"]==2
    assert result["items"][0]["id"]=="g3"
    assert result["review_status_changed"] is False
    assert path.read_bytes()==before


def test_qa_next_rejects_invalid_page_sizes(tmp_path):
    path=tmp_path/"qa.json"
    path.write_text(json.dumps({"status":"DRAFT_NOT_GOLD_DO_NOT_ACCEPT","cases":[]}))
    with pytest.raises(ValueError):
        qa.next_items(path,offset=-1)
    with pytest.raises(ValueError):
        qa.next_items(path,limit=25)
