"""Natural grade vocabulary + sentence quotas and immutable-source behavior."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import json
import pytest
from fastapi.testclient import TestClient
from src.question_answering import multigrade_vocab_bundle_v1 as m
from src.robot import education_client
from src.web import db,routes_robot
from src.web.app import app

Q="Cho tui 3 từ vựng lớp 5 và đặt câu với chúng"

@pytest.mark.parametrize("q,g,w,s,v",[
    (Q,5,3,1,None),
    ("Lấy ba từ vựng lớp 5 rồi viết câu cho từng từ",5,3,1,None),
    ("Cho 3 từ vựng lớp 5 tập 2 và đặt 2 câu cho mỗi từ",5,3,2,2),
    ("Lớp 5 cho 2 từ vựng, đặt 3 câu với các từ đó",5,2,3,None),
    ("Lớp 4: lấy 3 từ vựng rồi viết một câu với mỗi từ",4,3,1,None),
])
def test_natural_example_quota(q,g,w,s,v):
    x=m.parse_multigrade_vocab_request(q)
    assert (x.grades,x.words_per_grade,x.examples_per_word,x.volume,x.compact_examples)==((g,),w,s,v,True)

@pytest.mark.parametrize("q",[
    "Cho 3 từ vựng lớp 5.",
    "Đặt câu với từ book lớp 5.",
    "Cho 3 từ vựng Unit 8 lớp 5 và đặt câu với chúng",
])
def test_does_not_override_simple_or_tighter_scope(q):
    assert m.parse_multigrade_vocab_request(q) is None

def test_existing_multigrade_explicit_counts_unchanged():
    x=m.parse_multigrade_vocab_request("12 lớp, mỗi lớp 3 từ vựng, nghĩa, IPA và 2 câu ví dụ")
    assert (x.expected_words,x.expected_sentences,x.compact_examples)==(36,72,False)

def test_grade_examples_exact_pdf_on_both_chat_surfaces():
    records=[]
    with TemporaryDirectory() as td, patch.object(db,"DEFAULT_DB_PATH",Path(td)/"qa.sqlite"),       patch.object(routes_robot.s,"start_runtime",lambda *a,**k:None),       patch.object(routes_robot.s,"_auth_required",return_value=False),       patch.object(routes_robot.s,"_education_busy",return_value=False),       patch.object(routes_robot.s,"_education_session",return_value=education_client.Session(require_lesson_scope=True)),       patch.object(routes_robot,"_perform_education_tts",side_effect=AssertionError("no hardware")),       TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50100)) as c:
        for k,r in [(True,True),(True,False),(False,True)]:
            for surface in ("nlp","robot"):
                scope=dict(grade_scope=5,unit_scope=None,kb_enabled=k,rag_enabled=r,ollama_enabled=False)
                if surface=="nlp":
                    x=c.post("/api/chat",json={**scope,"question":Q,"session_id":"voc-"+uuid4().hex,"use_qwen3":False})
                else:
                    y=c.post("/api/robot/education/configure",json={**scope,"robot_id":"web"})
                    assert y.status_code==200,y.text
                    x=c.post("/api/robot/education/chat",json={"question":Q,"robot_id":"web","speak":False})
                z=x.json();text=z.get("answer_text") or ""
                rec={"surface":surface,"kb":k,"rag":r,"http":x.status_code,"route":z.get("route"),"error":z.get("error"),"answer":text,"evidence":z.get("evidence") or []}
                records.append(rec)
                good=(x.status_code==200 and not z.get("error") and "3/3 từ vựng lớp 5" in text
                      and "3/3 câu ví dụ trích từ sách" in text and "be'side" not in text and rec["evidence"])
                rec["pass"]=bool(good)
    p=Path("data/reports/qa/qa_grade5_examples_natural_final_20261221.json")
    p.write_text(json.dumps(records,ensure_ascii=False,indent=2),"utf8")
    assert all(x["pass"] for x in records),[r for r in records if not r["pass"]]
