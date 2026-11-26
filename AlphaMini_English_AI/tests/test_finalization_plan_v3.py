"""Release-candidate pipeline must not self-certify or alter production."""
import json
import re

import pytest
from src.ingestion.grade_collections import build_collections
from scripts.finalize_v3_staging import run, source_plan
from scripts.prepare_qa_gold_review_v3 import propose
from scripts.qa_v3_full_corpus_smoke import choose_source_page


def test_release_plan_is_nonexecuting_and_eight_sha_sources():
    actual=[child for group in build_collections()["collections"]
            for child in group["children"]]
    if len(actual)!=8:
        pytest.skip("Legacy 8-source/630-page release plan superseded by 16-source KB; use v4 acceptance")
    children,_=source_plan()
    assert len(children)==8
    assert len({c["source_sha256"] for c in children})==8
    assert sum(c["pdf_total_pages"] for c in children)==630
    plan=run(execute=False)
    assert plan["status"]=="PLAN"
    assert plan["production_written"] is False
    assert plan["staging_requested"] is False
    assert plan["source_graphs"]==[]


def test_gold_draft_240_bilingual_source_provenance():
    draft=propose(minimum=240)
    cases=draft["cases"]
    assert len(cases)==240
    assert all(c["review_status"]=="PENDING" for c in cases)
    assert all(re.fullmatch(r"[a-f0-9]{64}",c["page_sha256"])
               for c in cases if not c["expected_empty"])
    assert sum(c["expected_empty"] for c in cases)>=16
    assert all(c["page"]==999 and c["expected_text"]==[]
               for c in cases if c["expected_empty"])
    assert {"en","vi"}=={c["language"] for c in cases}
    official={child["source_sha256"] for group in build_collections()["collections"]
              for child in group["children"] if child["status"]=="COMPLETE"}
    assert {c["source_sha256"] for c in cases}==official
    assert len({c["intent"] for c in cases})>=3
    assert len({c["id"] for c in cases})==len(cases)


def test_live_qa_page_selection_does_not_depend_on_model(tmp_path):
    folder=tmp_path/"ds-test"
    folder.mkdir()
    (folder/"dataset.json").write_text(json.dumps({
        "pages":[{"page_number":35,"blocks":[{"block_id":"one"}]},
                 {"page_number":17,"blocks":[{"block_id":"two"}]},
                 {"page_number":1,"blocks":[]}]
    }),encoding="utf-8")
    assert choose_source_page(folder)==35
