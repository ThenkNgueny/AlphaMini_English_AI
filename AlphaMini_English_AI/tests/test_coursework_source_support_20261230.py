"""Exercise enrichment end-to-end, with grade scope and source-only answer exposure."""
import pytest
from uuid import uuid4
from test_full_book_section_reconciliation_20261230 import client

@pytest.mark.parametrize("mode",["kb","rag","hybrid"])
@pytest.mark.parametrize("ask",[
 ("Cho đáp án các bài tập trang PDF 35 lớp 4 tập 1",4,"Britain",True),
 ("Cho bài tập trang PDF 35 lớp 4 tập 1, không đưa đáp án",4,"**Đáp án suy ra từ nguồn sách:**",False),
 ("Các bài tập trang PDF 7 lớp 1 tập 1",1,"Track 3",True),
])
def test_coursework_source_support(client,mode,ask):
 q,g,expected,has=ask
 d=client.post("/api/chat",json=dict(question=q,session_id=uuid4().hex,grade_scope=g,kb_enabled=mode!="rag",rag_enabled=mode!="kb",ollama_enabled=False)).json()
 assert not d.get("error") and d.get("evidence"),d
 assert (expected in d["answer_text"])==has,d
 if "đáp án" in q.lower() and "không đưa" not in q:
  assert "Đáp án suy ra từ nguồn sách" in d["answer_text"],d
  assert "Không phải đáp án chính thức của nhà xuất bản." not in d["answer_text"],d
  assert "PDF trang" in d["answer_text"] or "trang PDF" in d["answer_text"],d
 if "không đưa" in q:
  assert not any("source_answer_key" in row for row in d.get("rows",[])),d

def test_no_answer_leak_on_negation():
 from src.question_answering.coursework_enrichment_v1 import wants_answers
 assert wants_answers("Cho đáp án bài tập")
 assert wants_answers("Nội dung từng phần, bài tập văn bản và đáp án. Không lấy bài nghe.")
 assert not wants_answers("Cho tất cả bài tập, đừng hiển thị đáp án")
 assert not wants_answers("Show exercises but do not reveal the answers")
 assert not wants_answers("Cho bài tập nhưng không đưa đáp án")
 assert not wants_answers("Provide exercises without answers")
 assert not wants_answers("Give me questions and do not show the answer key")


@pytest.mark.parametrize("mode",["kb","rag","hybrid"])
def test_robot_coursework_support(client,monkeypatch,mode):
 from src.web import routes_robot
 from src.robot import education_client
 session=education_client.Session(require_lesson_scope=True)
 monkeypatch.setattr(routes_robot.s,"_education_session",lambda _:session)
 monkeypatch.setattr(routes_robot.s,"_education_busy",lambda _:False)
 def core(path,body=None,timeout=90):
  r=client.post(path,json=body) if body is not None else client.get(path)
  r.raise_for_status();return r.json()
 monkeypatch.setattr(education_client,"request",core)
 core("/api/robot/education/configure",{"robot_id":"web","grade_scope":4,"kb_enabled":mode!="rag","rag_enabled":mode!="kb","ollama_enabled":False})
 d=core("/api/robot/education/chat",dict(robot_id="web",question="Cho đáp án các bài tập trang PDF 35 lớp 4 tập 1",speak=False))
 assert not d.get("error") and d.get("evidence") and "Britain" in d["answer_text"],d
 assert d["spoken_text"] and all(x not in d["spoken_text"] for x in ("SourceBlock","Fuseki","Gold")),d
