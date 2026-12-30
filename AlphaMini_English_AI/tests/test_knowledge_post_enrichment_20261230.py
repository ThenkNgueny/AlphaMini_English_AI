"""Post-enrichment runtime regression, immutable textbook and isolated chat."""
import pytest
from uuid import uuid4
from fastapi.testclient import TestClient
from src.web import routes_robot,db
from src.web.app import app
from src.robot import education_client
from src.kb.fuseki_client import FusekiClient
from src.question_answering.learner_composed_qa_v1 import parse

@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"knowledge.sqlite")
    monkeypatch.setattr(routes_robot.s,"start_runtime",lambda:None)
    monkeypatch.setattr(routes_robot.s,"_education_busy",lambda _:False)
    def blocked(*args,**kwargs):raise AssertionError("No write to production or hardware")
    monkeypatch.setattr(FusekiClient,"update",blocked)
    monkeypatch.setattr(routes_robot,"_perform_education_tts",blocked)
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50100)) as c:
        yield c

@pytest.mark.parametrize("g,u",[(1,3),(2,6),(3,7),(4,17),(5,15),(6,5),(7,8),(8,10),(9,1),(10,2),(11,8),(12,6)])
def test_grammar_only_has_safe_robot_voice(client,monkeypatch,g,u):
    session=education_client.Session(require_lesson_scope=True)
    monkeypatch.setattr(routes_robot.s,"_education_session",lambda _:session)
    def core(path,body=None,timeout=90):
        r=client.post(path,json=body) if body is not None else client.get(path)
        r.raise_for_status()
        return r.json()
    monkeypatch.setattr(education_client,"request",core)
    core("/api/robot/education/configure",{"robot_id":"web","grade_scope":g,"unit_scope":u,"kb_enabled":True,"rag_enabled":True,"ollama_enabled":False})
    d=core("/api/robot/education/chat",dict(robot_id="web",question=f"Explain the grammar in Unit {u} Grade {g}",speak=False))
    st=d["spoken_text"]
    assert st and len(st)<=320 and d["evidence"] and not d.get("error")
    assert all(token not in st for token in ("PDF","Fuseki","SourceBlock","OCR","Gold"))
    assert "màn hình" in st

@pytest.mark.parametrize("q",["Cho em nghĩa tiếng Việt của board trong Unit 8 lớp 5","What does board mean in Vietnamese in Unit 8 Grade 5"])
def test_contextual_gloss_not_masquerading_as_wordlist(client,q):
    d=client.post("/api/chat",json={"question":q,"session_id":uuid4().hex,"grade_scope":5,"kb_enabled":True,"rag_enabled":False,"ollama_enabled":False}).json()
    assert "cái bảng" in d["answer_text"] and "trang PDF 59" in d["answer_text"] and not d.get("error")
    assert "không phải mục từ Wordlist" in d["answer_text"] and "IPA" not in d["answer_text"]
    assert any(e["raw"]["kind"]=="contextual_vocabulary" and e["raw"]["page"]=="59" for e in d["evidence"])

def test_contextual_not_borrowed_to_other_unit_or_printed_list(client):
    for q in ["Cho em nghĩa của board trong bảng từ vựng Unit 8 lớp 5","Cho em nghĩa tiếng Việt của board trong Unit 7 lớp 5"]:
        p=parse(q,5)
        assert p.words==("board",)
        d=client.post("/api/chat",json={"question":q,"grade_scope":5,"session_id":uuid4().hex,"kb_enabled":True,"rag_enabled":False,"ollama_enabled":False}).json()
        assert "cái bảng" not in d["answer_text"] and not d["evidence"]

def test_robot_contextual_gloss_voice(client,monkeypatch):
    session=education_client.Session(require_lesson_scope=True)
    monkeypatch.setattr(routes_robot.s,"_education_session",lambda _:session)
    def core(path,body=None,timeout=90):
        r=client.post(path,json=body) if body is not None else client.get(path)
        r.raise_for_status()
        return r.json()
    monkeypatch.setattr(education_client,"request",core)
    core("/api/robot/education/configure",{"robot_id":"web","grade_scope":5,"unit_scope":8,"kb_enabled":True,"rag_enabled":False,"ollama_enabled":False})
    d=core("/api/robot/education/chat",dict(robot_id="web",question="What does board mean in Vietnamese in Unit 8 Grade 5",speak=False))
    assert "cái bảng" in d["answer_text"] and "cái bảng" in d["spoken_text"]
    assert "Trong câu này" in d["spoken_text"] and "PDF" not in d["spoken_text"]

@pytest.mark.parametrize("g,v,u",[(3,1,1),(3,2,11),(4,1,1),(4,2,11),(5,1,1),(5,2,11)])
def test_multifact_title_keeps_physical_source_when_pedagogy_has_untitled_rows(client,g,v,u):
    q=f"Name Unit {u} and give one sourced English sentence from it in Grade {g} Volume {v}."
    d=client.post("/api/chat",json={"question":q,"grade_scope":g,"session_id":uuid4().hex,"kb_enabled":True,"rag_enabled":False,"ollama_enabled":False}).json()
    assert not d.get("error"),d.get("answer_text")
    assert "Câu tiếng Anh có nguồn" in d["answer_text"]
    assert d["evidence"] and all(str(e["raw"]["grade"])==str(g) and str(e["raw"]["volume"])==str(v) and str(e["raw"]["unit_number"])==str(u) for e in d["evidence"])
