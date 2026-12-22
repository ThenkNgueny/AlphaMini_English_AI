"""Independent machine candidate regressions: no Gold review promotion."""
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient

from scripts.competency_rubrics_v2 import score_case
from scripts.competency_gold_v1 import source_issues, current_coverage, coverage_scope
from src.web.app import app
from src.web import db
from src.question_answering.cross_grade_query_v1 import parse_cross_grade_request
from src.question_answering.source_unit_clarification_v1 import parse_unit_clarification, parse_unit_title_locations
from src.question_answering.source_reverse_provenance_v3 import _anchors

Q=Path("data/reports/qa")
@pytest.mark.parametrize("text,expected",[
    ("In which registered grades does 'a farmer' appear?","a farmer"),
    ("In which registered grades does 'a horse' appear?","a horse"),
    ("Which Grade 4 lesson uses the word 'careful' in a sentence?",None),
])
def test_cross_grade_parser(text,expected):
    request=parse_cross_grade_request(text)
    assert (request.value if request else None)==expected

def test_plural_lookup_not_interrupted_by_single_study_clarification():
    text="Các Unit tên 'Our summer holidays' nằm ở những lớp và tập nào?"
    assert parse_unit_clarification(text) is None and parse_unit_title_locations(text)
    assert parse_unit_clarification("Tôi muốn học Unit 'Our summer holidays', lớp nào?")

def test_reverse_source_candidate_preserves_short_words():
    assert "can i give you a hand?" in _anchors("Can I give you a hand?")
    assert any("you a hand" in x for x in _anchors("Can I give you a hand?"))

def test_source_lookup_machine_cases():
    baseline=json.loads((Q/"qa_384_machine_precheck_20261221.json").read_text("utf8"))
    fixture=json.loads(Path("data/qa_eval/competency_gold_candidates_v1.json").read_text("utf8"))
    by_id={x["id"]:x for x in fixture["cases"]}
    cases=[x for x in baseline["cases"] if x["verdict"]=="FAIL" and x["cq_id"] in {"CQ11","CQ12","CQ16"}]
    assert len(cases)==8
    coverage=current_coverage()
    records=[]
    with TemporaryDirectory() as tmp,patch.object(db,"DEFAULT_DB_PATH",Path(tmp)/"qa.sqlite"),TestClient(app) as c:
        for before in cases:
            x=by_id[before["id"]]
            assert not source_issues(x)
            response=c.post("/api/chat",json={"question":x["question"],"kb_enabled":True,"rag_enabled":False,"ollama_enabled":False})
            actual=response.json()
            score=score_case(x,actual,http_status=response.status_code,source_ok=True,source_scope=coverage_scope(
                coverage,grade=x["grade"],volume=x["volume"]))
            records.append({"id":x["id"],"verdict":score["verdict"],"facets":score["facet_results"],
                            "route":actual.get("route"),"answer":actual.get("answer_text"),
                            "rows":actual.get("rows",[])[:20]})
    (Q/"qa_source_links_targeted_20261221.json").write_text(json.dumps(records,ensure_ascii=False,indent=2),"utf8")
    assert all(x["verdict"]=="PASS" for x in records),[(x["id"],x["facets"]) for x in records if x["verdict"]!="PASS"]
