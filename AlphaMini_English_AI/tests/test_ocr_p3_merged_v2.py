"""P3 dedup, independent Gold/P4 provenance and approval-boundary checks."""
from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path

from scripts.execute_ocr_gold_audit_v3 import OUTPUT,load
from scripts.plan_ocr_p3_merged_remediation_v2 import build


def test_p3_all_25487_unique_risks_partitioned_exactly_once():
    r=load(OUTPUT/"p3_remediation_batches_v2.json")
    assert r["status"]=="P3_FULL_25487_TRIAGE_BATCHED_NO_FALSE_HUMAN_APPROVAL"
    assert r["unique_at_risk"]==25487
    assert r["semantic_only"]==4763
    assert r["ocr_quality_only"]==17925
    assert r["both"]==2799
    assert r["source_books"]==16
    assert len(r["batches"])==r["review_batches"]
    assert sum(b["items"] for b in r["batches"])==25487
    assert all(1<=b["items"]<=100 for b in r["batches"])


def test_p3_all_risks_have_provenance_and_no_automatic_gold_approval():
    with (OUTPUT/"p3_merged_25487_priority.csv").open(encoding="utf-8-sig",newline="") as f:
        r=list(csv.DictReader(f))
    assert len(r)==25487
    assert len({(x["source_sha256"],x["page"],x["block_id"]) for x in r})==len(r)
    assert all(x["source_pdf_path"].endswith("/sources/original.pdf") for x in r)
    assert all(x["decision"]=="PENDING_PDF_REFERENCE_REVIEW" for x in r)
    assert all(not x["independent_pdf_reviewer"] for x in r)
    assert sum(x["in_gold_evidence"]=="True" for x in r)==35
    assert sum(x["in_p4_independent_sample"]=="True" for x in r)==144
    assert sum(x["root_cause_class"]=="ENCODING_RISK_UNVERIFIED" for x in r)==2


def test_three_chat_approved_source_corrections_do_not_approve_full_backlog():
    with (OUTPUT/"p3_merged_25487_priority.csv").open(encoding="utf-8-sig",newline="") as f:
        r=list(csv.DictReader(f))
    approved=[x for x in r if x["chat_approved_machine_proposal"]]
    assert len(approved)==3
    assert all(x["decision"]=="PENDING_PDF_REFERENCE_REVIEW" for x in approved)


def test_model_observed_encoding_cases_are_not_source_mutations():
    r=load(OUTPUT/"p3_encoding_two_visual_observations_v1.json")
    assert r["machine_cases"]==2
    assert r["published_source_mutated"] is False
    assert {x["visual_type"] for x in r["cases"]}=={
        "PAGE_FOOTER","TRANSLUCENT_WATERMARK_NON_LESSON"
    }
    assert all(x["original_pdf_sha256_verified"] is True for x in r["cases"])
    assert all(x["applied"] is False for x in r["cases"])


def test_p4_still_does_not_falsely_claim_cer_wer():
    gate=load(OUTPUT/"acceptance_gate.json")
    assert gate["status"]=="OCR_ACCEPTANCE_BLOCKED_REVIEW_NOT_COMPLETE"
    assert gate["p4"]["reviewed_samples"]==0
    assert gate["p4"]["total_samples"]==192
    assert gate["p4"]["CER"] is None
    assert gate["p4"]["WER"] is None
