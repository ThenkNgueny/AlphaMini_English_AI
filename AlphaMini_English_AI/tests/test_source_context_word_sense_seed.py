"""Evidence contracts for contextual pages and reviewed Word Sense seed."""
import hashlib
import json
from pathlib import Path

import pytest

from src.mapping.incremental_senses import SenseOccurrence, compare_to_existing

ROOT=Path(__file__).resolve().parents[1]
CONTEXT=ROOT/"data/reports/source_context_g3t2_pages68_70_20261110.json"
SENSES=ROOT/"data/reports/reviewed_word_sense_seed_20261110.json"


def _dataset(dsid):
    return json.loads((ROOT/"data/datasets"/dsid/"dataset.json").read_text(encoding="utf-8"))


def _block(dsid, block_id):
    data=_dataset(dsid)
    return next((p["page_number"],b) for p in data["pages"] for b in p["blocks"] if b["block_id"]==block_id)


def test_context_evidence_is_exact_source_pdf_and_does_not_fabricate_review_unit():
    report=json.loads(CONTEXT.read_text(encoding="utf-8"))
    pdf=ROOT/report["source_pdf"]
    assert hashlib.sha256(pdf.read_bytes()).hexdigest()==report["source_sha256"]
    dataset=_dataset(report["dataset_id"])
    assert dataset["source_sha256"]==report["source_sha256"]
    pages={x["page"]:x for x in report["statements"]}
    assert {p["page_number"] for p in dataset["pages"]}=={69,70}
    assert pages[69]["verified_unit"]==20 and pages[69]["verified_lesson"]==3
    assert pages[70]["context"]=="standalone_review"
    assert pages[70]["verified_unit"] is None and pages[70]["must_not_inherit_unit_20"]
    assert any("Read and tick True or False" in b.get("normalized_text","")
               for b in next(p for p in dataset["pages"] if p["page_number"]==69)["blocks"])
    assert any("Review 4" in b.get("normalized_text","")
               for b in next(p for p in dataset["pages"] if p["page_number"]==70)["blocks"])


@pytest.mark.parametrize("case_index",[0,1,2,3])
def test_reviewed_word_sense_cases_are_backed_by_source_block(case_index):
    case=json.loads(SENSES.read_text(encoding="utf-8"))["cases"][case_index]
    for mention in case["mentions"]:
        page,block=_block(mention["dataset_id"],mention["block_id"])
        assert page==mention["page"]
        text=block.get("normalized_text","").casefold()
        assert case["label"].casefold() in text
    if case["decision"]=="UNKNOWN":
        assert case["review_status"]=="needs_review"


def test_reviewed_football_match_and_can_false_merge_contradiction():
    cases=json.loads(SENSES.read_text(encoding="utf-8"))["cases"]
    football,can=cases[:2]
    def item(mention,label,pos,sense):
        return SenseOccurrence(
            dataset_id=mention["dataset_id"],block_id=mention["block_id"],
            label=label,pos=pos,sense_id=sense,
            source_block_uri=f"urn:test:{mention['dataset_id']}:{mention['block_id']}"
        )
    f1,f2=football["mentions"]
    assert len(compare_to_existing(
        [item(f1,"football","NOUN","football-sport")],
        [item(f2,"football","NOUN","football-sport")]
    ).matches)==1
    c1,c2=can["mentions"]
    assert len(compare_to_existing(
        [item(c1,"can",c1["pos"],c1["sense_id"])],
        [item(c2,"can",c2["pos"],c2["sense_id"])]
    ).rejected)==1
