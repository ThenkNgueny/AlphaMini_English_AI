"""Strict read-only corpus review audit: machine evidence != human approval."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from scripts.audit_review_evidence_v3 import audit, digest


def _create(tmp_path):
    root=tmp_path/"datasets"
    identity=tmp_path/"identity.csv"
    sense=tmp_path/"senses.csv"
    draft=tmp_path/"qa.json"
    sha="a"*64
    dataset_id="ds-"+sha[:16]
    for idx in range(8):
        book_sha=f"{idx+1:x}"*64 if idx else sha
        ds="ds-"+book_sha[:16]
        folder=root/ds
        folder.mkdir(parents=True)
        page={"page_number":7,"blocks":[{"block_id":"block-1","normalized_text":"hello world"}]}
        (folder/"dataset.json").write_text(json.dumps({
            "source_sha256":book_sha,
            "dataset_id":ds,
            "source_filename":f"book-{idx}.pdf",
            "total_pages":10,
            "pages":[page]
        }),encoding="utf-8")
    def save_csv(path,rows):
        with path.open("w",encoding="utf-8",newline="") as stream:
            writer=csv.DictWriter(stream,fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
    save_csv(identity,[{
        "source_sha256":sha,"dataset_id":dataset_id,
        "first_block_id":"block-1","block_id":"block-1",
        "first_source_text":"hello world","second_source_text":"hello world",
        "first_page_number":"7","page_number":"7",
        "scoped_key":"source-occurrence","original_decision":"UNKNOWN",
        "review_status":"PENDING",
    }])
    save_csv(sense,[{
        "source_sha256":sha,"dataset_id":dataset_id,"block_id":"block-1",
        "page":"7","evidence_id":"evidence-1","review_status":"PENDING",
    }])
    (draft).write_text(json.dumps({
        "cases":[{"id":"qa-1","source_sha256":sha,"dataset_id":dataset_id,
                  "page":7,"page_sha256":digest(page),"review_status":"PENDING",
                  "expected_empty":False,"expected_text":["hello"],
                  "source_block_ids":["block-1"],"question":"What?", "language":"en",
                  "intent":"GET_PAGE_CONTENT"}]
    }),encoding="utf-8")
    return root,identity,sense,draft


def test_audit_does_not_approve_or_mutate(tmp_path):
    root,identity,sense,draft=_create(tmp_path)
    before={p:p.read_bytes() for p in [identity,sense,draft]}
    report=audit(datasets_root=root,identity_csv=identity,sense_csv=sense,qa_draft=draft)
    assert report["source_datasets"]==8
    assert report["source_pages"]==8
    assert report["queues"]["identity_unknown"]==1
    assert report["queues"]["word_sense_rows"]==1
    assert report["queues"]["qa_rows"]==1
    assert report["sample_issues"]==[]
    assert report["independent_gold_approval_granted"] is False
    assert report["original_pdf_visual_verification"] is False
    assert all(p.read_bytes()==before[p] for p in before)


def test_audit_detects_stale_sha_and_false_citation(tmp_path):
    root,identity,sense,draft=_create(tmp_path)
    doc=json.loads(draft.read_text(encoding="utf-8"))
    doc["cases"][0]["page_sha256"]="0"*64
    doc["cases"][0]["source_block_ids"]=["nonexistent"]
    draft.write_text(json.dumps(doc),encoding="utf-8")
    report=audit(datasets_root=root,identity_csv=identity,sense_csv=sense,qa_draft=draft)
    problems={item["problem"] for item in report["sample_issues"]}
    assert "STALE_PAGE_SHA256" in problems
    assert "CITATION_BLOCK_NOT_ON_PAGE" in problems
    assert "EXPECTED_FACT_NOT_IN_CITED_OCR_BLOCK" in problems
