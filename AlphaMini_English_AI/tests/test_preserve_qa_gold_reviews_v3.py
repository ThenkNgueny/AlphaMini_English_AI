"""Existing human QA approvals must survive draft reselection after OCR."""
import json

from scripts.prepare_qa_gold_review_v3 import propose,export


def test_approved_case_not_in_first_240_is_never_dropped(tmp_path,monkeypatch):
    import scripts.prepare_qa_gold_review_v3 as draft

    complete=propose(minimum=600)
    selected_ids={x["id"] for x in complete["cases"][:240]}
    old=next(x for x in complete["cases"][240:]
             if x["grade"]==1 and not x["expected_empty"]
             and x["id"] not in selected_ids)
    old=dict(old)
    old["review_status"]="APPROVED"
    old["reviewer"]="Independent English teacher"
    old["review_note"]="Verified against the physical textbook page."
    out=tmp_path/"gold_draft.json"
    out.write_text(json.dumps({"cases":[old]}),encoding="utf-8")
    result=export(out,minimum=240)
    after=json.loads(out.read_text(encoding="utf-8"))
    kept=next(x for x in after["cases"] if x["id"]==old["id"])
    assert kept["review_status"]=="APPROVED"
    assert kept["reviewer"]==old["reviewer"]
    assert result["approved_reviews_preserved"]==1
    assert len(after["cases"])>=241
