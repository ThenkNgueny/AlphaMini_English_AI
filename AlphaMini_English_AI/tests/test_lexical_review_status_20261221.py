"""An independent-attestation question must not become a lexical-value claim."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import json
import pytest
from fastapi.testclient import TestClient
from scripts.competency_gold_v1 import CANDIDATES
from scripts.competency_rubrics_v2 import score_case
from src.question_answering.lexical_review_status_v1 import lexical_review_status_answer
from src.robot import education_client
from src.web import db,routes_robot
from src.web.app import app

@pytest.mark.parametrize("q",[
    "Nghĩa và IPA của 'city' đã được xác minh độc lập chưa?",
    "Từ about: phiên âm đã được người duyệt xác nhận chưa?",
    "Phiên âm này đã qua giáo viên duyệt chưa?",
    "Has the IPA been verified by an independent reviewer?",
    "Are the meaning and IPA of 'school playground' independently verified?",
])
def test_status_intent(q):
    assert lexical_review_status_answer(q)

@pytest.mark.parametrize("q",[
    "Cho tui nghĩa và IPA của city",
    "Phiên âm từ live theo PDF gốc là gì?",
    "Tại sao QA Gold chưa xác minh độc lập?",
    "Hãy duyệt độc lập cho toàn bộ kho từ vựng",
    "Giải thích tại sao cần kiểm chứng độc lập.",
    "Please verify independently the meaning of book",
])
def test_preserve_requests_that_do_not_ask_attestation_status(q):
    assert lexical_review_status_answer(q) is None

def test_original_cases_and_robot_grade_context():
    f=json.loads(CANDIDATES.read_text("utf8"))
    cases=[x for x in f["cases"] if x["cq_id"]=="CQ07"]
    records=[]
    with TemporaryDirectory() as td, patch.object(db,"DEFAULT_DB_PATH",Path(td)/"qa.sqlite"), patch.object(
        routes_robot.s,"start_runtime",lambda *a,**k:None), patch.object(
        routes_robot.s,"_auth_required",return_value=False),patch.object(
        routes_robot.s,"_education_busy",return_value=False),patch.object(
        routes_robot.s,"_education_session",return_value=education_client.Session(require_lesson_scope=True)),patch.object(
        routes_robot,"_perform_education_tts",side_effect=AssertionError("no hardware")), TestClient(
        app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50100)) as c:
        for case in cases:
            x=c.post("/api/chat",json={"question":case["question"],"session_id":"cq07-"+uuid4().hex,
                                        "kb_enabled":True,"rag_enabled":False,"ollama_enabled":False})
            z=x.json();verdict=score_case(case,z,http_status=x.status_code,source_ok=True)
            ok=(x.status_code==200 and z.get("intent")=="LEXICAL_REVIEW_STATUS"
                and verdict["verdict"]=="PASS" and not z.get("evidence"))
            records.append({"id":case["id"],"target":"chat_nlp","ok":ok,"answer":z.get("answer_text")})
        for kb,rag in [(True,True),(True,False),(False,True)]:
            y=c.post("/api/robot/education/configure",json={"robot_id":"web","grade_scope":5,"unit_scope":1,
                                                             "kb_enabled":kb,"rag_enabled":rag,"ollama_enabled":False})
            assert y.status_code==200,y.text
            x=c.post("/api/robot/education/chat",json={"question":cases[10]["question"],"robot_id":"web","speak":False})
            z=x.json(); verdict=score_case(cases[10],z,http_status=x.status_code,source_ok=True)
            records.append({"id":cases[10]["id"],"target":"robot_simulator","kb":kb,"rag":rag,
                            "ok":z.get("intent")=="LEXICAL_REVIEW_STATUS" and verdict["verdict"]=="PASS",
                            "answer":z.get("answer_text")})
    out=Path("data/reports/qa/cq07_independent_review_status_recheck_20261221.json")
    out.write_text(json.dumps({"cases":len(records),"passed":sum(x["ok"] for x in records),"rows":records},ensure_ascii=False,indent=2),"utf8")
    assert len(records)==33 and all(x["ok"] for x in records),[r for r in records if not r["ok"]]
