"""Regression from the learner screenshot, not a rephrased substitute."""
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import json
import pytest
from fastapi.testclient import TestClient
from src.rag.kb_adapter import KBDataReader
from src.question_answering.multigrade_vocab_bundle_v1 import parse_multigrade_vocab_request
from src.robot import education_client
from src.web import db,routes_robot
from src.web.app import app

Q="Cho tui 3 từ vựng lớp 5, mỗi từ cho 1 câu tiếng Anh có chứa đúng từ đó và ghi trang PDF."

@pytest.mark.parametrize("text,w,n",[
    (Q,3,1),
    ("Cho 3 từ vựng lớp 5 và 2 câu ví dụ cho mỗi từ; ghi nguồn PDF.",3,2),
    ("Cho 2 từ vựng lớp 4 tập 2, mỗi từ cho 1 câu tiếng Anh và ghi trang PDF.",2,1),
])
def test_grade_with_visible_pdf_page_is_learner_friendly(text,w,n):
    x=parse_multigrade_vocab_request(text)
    assert x.words_per_grade==w and x.examples_per_word==n
    assert x.compact_examples and x.include_source and not x.include_technical_source

def test_raw_metadata_only_if_requested():
    x=parse_multigrade_vocab_request(Q+" Cho thêm SourceBlock và graph.")
    assert x.include_technical_source
    assert parse_multigrade_vocab_request(Q.replace("lớp 5","Unit 8 lớp 5")) is None

def test_screenshot_both_chat_surfaces_and_grade_selections():
    r=KBDataReader()
    raw={}
    for volume in (1,2):
        book=r.registered_source(5,volume)
        for page in r._dataset(book)["pages"]:
            n=int(page["page_number"])
            raw[volume,n]=" ".join(b.get("normalized_text","") for b in page.get("blocks",[]))
    records=[]
    with TemporaryDirectory() as td,patch.object(db,"DEFAULT_DB_PATH",Path(td)/"q.sqlite"),patch.object(
        routes_robot.s,"start_runtime",lambda *args,**kw:None),patch.object(
        routes_robot.s,"_auth_required",return_value=False),patch.object(
        routes_robot.s,"_education_busy",return_value=False),patch.object(
        routes_robot.s,"_education_session",return_value=education_client.Session(require_lesson_scope=True)),patch.object(
        routes_robot,"_perform_education_tts",side_effect=AssertionError("no robot hardware")),TestClient(
        app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50300)) as c:
        for grade in (5,None):
            for k,r in ((True,True),(True,False),(False,True)):
                for t in ("nlp","simulator"):
                    scope=dict(grade_scope=grade,unit_scope=None,kb_enabled=k,rag_enabled=r,ollama_enabled=False)
                    if t=="nlp":
                        z=c.post("/api/chat",json={**scope,"question":Q,"session_id":"p5-"+uuid4().hex,"use_qwen3":False})
                    else:
                        cfg=c.post("/api/robot/education/configure",json={**scope,"robot_id":"web","all_grades":grade is None})
                        assert cfg.status_code==200,cfg.text
                        z=c.post("/api/robot/education/chat",json={"question":Q,"robot_id":"web","speak":False})
                    o=z.json();a=o.get("answer_text","")
                    words=re.findall(r"(?m)^\d+[.] \*\*([^*]+)\*\*",a)
                    quotes=re.findall(r"(?m)^\s+- (.+) \(tập (\d+), Unit \d+, PDF trang (\d+)\)$",a)
                    good=(z.status_code==200 and not o.get("error") and len(set(words))==len(quotes)==3
                          and all(re.search(r"(?<![A-Za-z])"+re.escape(w)+r"(?![A-Za-z])",q[0],re.I)
                                  and q[0] in raw[int(q[1]),int(q[2])] for w,q in zip(words,quotes))
                          and all(x not in a for x in ("be'side","SourceBlock","urn:","không yêu cầu","chưa xác minh"))
                          and bool(o.get("evidence")))
                    records.append({"target":t,"grade_filter":grade,"mode":o.get("route"),"ok":bool(good),"answer":a})
    p=Path("data/reports/qa/qa_grade5_screenshot_pdf_citation_20261221.json")
    p.write_text(json.dumps({"passed":sum(r["ok"] for r in records),"rows":records},ensure_ascii=False,indent=2),"utf8")
    assert len(records)==12 and all(r["ok"] for r in records),[r for r in records if not r["ok"]]
