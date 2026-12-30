"""Acceptance regressions for repaired source Wordlist, Gold queue and robot gates."""
from __future__ import annotations

import csv,json
from pathlib import Path

from src.rag.kb_adapter import KBDataReader
from src.question_answering.unit_wordlist_shared_source_v1 import source_bound_unit_candidates
from src.question_answering.unit_wordlist_p4_source_guard_v1 import learner_ipa
from scripts.robot_physical_e2e_readiness_v1 import evaluate

ROOT=Path(__file__).resolve().parents[1]


def test_source_checked_added_headwords_receive_only_offline_us_reference():
    reader=KBDataReader()
    book=reader.registered_source(7,1)
    profile=json.loads((reader.profiles_root/book.source_sha256/"unit-01.json").read_text("utf8"))
    rows=source_bound_unit_candidates(profile,reader)
    for word in ("benefit","patient"):
        matched=[row for row in rows if row["word"]==word]
        assert len(matched)==1
        row=matched[0]
        ipa,status=learner_ipa(row)
        assert ipa.startswith("/") and ipa.endswith("/")
        assert status=="dictionary_reference_not_gold"
        assert row["display_ipa_origin"]=="cmudict_0_7b_en_us_external_reference_not_gold"
        assert row["source"]["graph"]=="urn:alphamini:kb-v3:source:"+book.source_sha256


def test_current_wordlist_coverage_never_equates_source_to_human_gold():
    result=json.loads((ROOT/"data/reports/wordlist_effective_coverage_v3.json").read_text("utf8"))
    assert result["units"]==170 and result["source_books"]==16
    assert result["total_rows"] == (result["effective_pairs"]+result["incomplete_pairs"])
    assert result["incomplete_pairs"]==(
        result["missing_meaning"]+result["missing_ipa"]-result["missing_both"])
    assert result["human_gold_approved"] is False
    assert result["review_required"]>=result["incomplete_pairs"]


def test_all_review_queues_split_without_dropping_unapproved_items():
    with (ROOT/"data/reports/wordlist_review_queue_v3.csv").open(encoding="utf-8-sig") as f:
        source=list(csv.DictReader(f))
    with (ROOT/"data/reports/wordlist_missing_only_v3.csv").open(encoding="utf-8-sig") as f:
        missing=list(csv.DictReader(f))
    with (ROOT/"data/reports/wordlist_complete_but_unapproved_v3.csv").open(encoding="utf-8-sig") as f:
        review=list(csv.DictReader(f))
    assert len(source)==len(missing)+len(review)
    assert all(item["review_status"]=="PENDING" for item in source)
    assert all(item["source_sha256"] and item["source_block_id"] for item in source)
    assert all(item["review_priority"] in
        {"both_missing","meaning_missing","ipa_missing"} for item in missing)
    assert all(item["review_priority"]=="source_quality_review" for item in review)


def test_gold_review_package_has_no_fabricated_human_approvals():
    summary=json.loads((ROOT/"data/reports/qa/independent_gold_review_status_v1.json").read_text("utf8"))
    assert summary["candidate_count"]>=160
    assert summary["source_identity_issues"]==0
    assert summary["human_gold_complete"] is False
    with (ROOT/"data/reports/qa/independent_gold_review_queue_v1.csv").open(encoding="utf-8-sig") as file:
        rows=list(csv.DictReader(file))
    assert len(rows)==summary["candidate_count"]
    assert all(row["review_status"]=="PENDING" for row in rows)
    assert all(not row["reviewer"] and not row["original_pdf_checked"] for row in rows)


def test_robot_physical_preflight_must_not_self_attest_hardware():
    web={"status":"ok"}
    health={"components":[{"id":"worker","state":"ready"}]}
    asr={"ok":True,"offline":True,"model":"small"}
    remembered={"robots":[{"robot_id":"one","connected":False,"online":False}]}
    blocked=evaluate(web,health,remembered,asr,True)
    assert blocked["status"]=="BLOCKED_PHYSICAL_TEST"
    assert not blocked["hardware_e2e_approved"]
    live={"robots":[{"robot_id":"one","connected":True,"online":True}]}
    ready=evaluate(web,health,live,asr,True)
    assert ready["status"]=="READY_FOR_PHYSICAL_TEST_NOT_PASSED"
    assert not ready["hardware_e2e_approved"]

