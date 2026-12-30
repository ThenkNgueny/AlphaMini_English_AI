"""Independent bilingual holdouts: scope/intent + physical title/grammar proof."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient
from src.web.app import app
from src.web import db,routes_robot
from src.robot import education_client as edu
from src.kb.fuseki_client import FusekiClient
from src.question_answering.learning_selection_v1 import grade_reply,parse_selection
from src.question_answering.source_unit_title_focus_v1 import is_title_only
from src.question_answering.source_grammar_focus_v1 import concept,concepts

@pytest.mark.parametrize("question",[
    "No, continue Grade 4.", "Please stay in Grade four.",
    "I want to remain in the current grade.", "I would like to keep studying Grade 4.",
])
def test_english_explicit_retention(question):
    assert grade_reply(question,4,5)=="retain"
    assert grade_reply(question,4)=="retain"

@pytest.mark.parametrize("question",["No, don't switch to Grade 5.","No, thanks.","Do not change to grade five."])
def test_english_pending_rejection(question):
    assert grade_reply(question,4,5)=="retain"
    assert grade_reply(question,4)=="negative"

@pytest.mark.parametrize("question",["Yes, continue.","Sure, go on.","OK","Go on please."])
def test_english_ambiguous_never_consent(question):
    assert grade_reply(question,4,5)=="ambiguous"
    assert parse_selection(question) is None

def test_scope_command_explicit_vs_factual():
    assert parse_selection("I want to study all grades.").all_grades
    assert parse_selection("Choose Grade 4 Unit 2").unit==2
    assert parse_selection("Switch to Grade five please.").grade==5
    assert parse_selection("What does Grade 5 teach?") is None
    assert grade_reply("No, continue Grade 5.",4,5) is None

def test_title_intent_only_not_multi_facets():
    assert is_title_only("What is the title of Unit 1?")
    assert is_title_only("What is Unit 3 called?")
    assert is_title_only("Tell me just the name of Unit 8 in Grade 4")
    assert is_title_only("Unit 1 lớp 4 tên gì?")
    assert not is_title_only("Unit 1 tên gì và cho từ vựng?")
    assert not is_title_only("What is the title and grammar of Unit 1?")
    assert not is_title_only("What is Unit 1 about?")
    assert not is_title_only("So sánh tên Unit 1 và Unit 2")

def test_grammar_topic_aliases_and_contrast():
    assert concept("Give some examples of comparative adverbs")== "comparative_adverbs"
    assert set(concepts("Explain the difference between comparative adjectives and comparative adverbs"))=={"comparative","comparative_adverbs"}
    assert set(concepts("Phân biệt so sánh hơn của tính từ và trạng từ"))=={"comparative","comparative_adverbs"}
    assert concept("Explain the passive voice")=="passive"

@pytest.fixture
def live(tmp_path,monkeypatch):
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"qa.sqlite")
    monkeypatch.setattr(routes_robot.s,"start_runtime",lambda:None)
    monkeypatch.setattr(routes_robot.s,"_auth_required",lambda:False)
    monkeypatch.setattr(routes_robot.s,"_education_busy",lambda *a:False)
    monkeypatch.setattr(routes_robot,"_perform_education_tts",lambda *a:pytest.fail("No hardware"))
    monkeypatch.setattr(FusekiClient,"update",lambda *a,**kw:pytest.fail("No Fuseki write"))
    monkeypatch.setattr(FusekiClient,"upload_turtle",lambda *a,**kw:pytest.fail("No Fuseki write"))
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",51019)) as c:
        def choose(grade,unit=None, *, target="robot",kb=True,rag=True):
            session=edu.Session(require_lesson_scope=True)
            def core(path,body=None,timeout=60):
                r=c.post(path,json=body) if body is not None else c.get(path)
                assert r.is_success,r.text
                return r.json()
            monkeypatch.setattr(routes_robot.s,"_education_session",lambda *a:session)
            monkeypatch.setattr(edu,"request",core)
            scope=dict(grade_scope=grade,unit_scope=unit,kb_enabled=kb,rag_enabled=rag,ollama_enabled=False,tutor_chat_enabled=False)
            if target=="robot":
                s=c.post("/api/robot/education/configure",json=dict(robot_id="web",all_grades=False,**scope))
                assert s.is_success,s.text
            def ask(q):
                if target=="robot":
                    r=c.post("/api/robot/education/chat",json=dict(robot_id="web",question=q,speak=False))
                else:
                    r=c.post("/api/chat",json=dict(question=q,session_id=session.sid,**scope))
                assert r.is_success,r.text
                return r.json()
            return ask
        yield choose

@pytest.mark.parametrize("target",["nlp","robot"])
def test_real_english_scope_retention(live,target):
    ask=live(4,target=target)
    d=ask("Show me the vocabulary of Grade 5 Unit 11.")
    assert d["route"]=="learning_grade_conflict" and d["grade_scope"]==4
    assert not d["evidence"]
    d=ask("Sure, go on.")
    assert not d["evidence"] and d["route"]=="learning_grade_conflict"
    d=ask("No, continue Grade 4.")
    assert d["route"]=="learning_grade_retained"
    assert d["grade_scope"]==4 and not d["evidence"]
    assert "lớp 4" in d["answer_text"]

@pytest.mark.parametrize("target",["nlp","robot"])
@pytest.mark.parametrize("kb,rag",[(True,False),(False,True)])
def test_real_title_is_concise_and_verified(live,target,kb,rag):
    ask=live(4,target=target,kb=kb,rag=rag)
    d=ask("Tell me just the name of Unit 8.")
    assert d["route"]=="source_bound_unit_title",d["answer_text"]
    assert d["intent"]=="GET_UNIT_TITLE"
    assert "My favourite subjects" in d["answer_text"]
    assert len(d["answer_text"])<250
    assert d["evidence"] and all(int(x["raw"]["page"])==58 and int(x["raw"]["grade"])==4 and int(x["raw"]["unit_number"])==8 for x in d["evidence"])

@pytest.mark.parametrize("target",["nlp","robot"])
def test_real_grammar_comparison_focused_anchored(live,target):
    ask=live(8,2,target=target)
    d=ask("Compare comparative adjectives and comparative adverbs in Unit 2. Give three examples and cite source pages.")
    assert d["route"]=="source_bound_grammar_explanation",d["answer_text"]
    text=d["answer_text"]
    assert "comparative adjective" in text and "comparative adverb" in text
    assert "Ba cặp ví dụ" in text and "1." in text and "3." in text
    assert "không trích sách" in text and "PDF trang 19" in text
    # The original scanned Grade 8 PDF was visually checked: p19 is the
    # Unit 2 syllabus, p22 is A Closer Look 2 comparative adverbs instruction.
    # Assert both exact physical anchors rather than forbidding the real
    # grammar page now included by the verified enrichment.
    from src.rag.kb_adapter import KBDataReader
    reader=KBDataReader();book=reader.registered_source(8,1)
    anchors={(int(p["page_number"]),b["block_id"]):b.get("normalized_text")
             for p in reader._dataset(book)["pages"] for b in p["blocks"]}
    assert d["evidence"]
    rows=[x["raw"] for x in d["evidence"]]
    assert {int(x["page"]) for x in rows}=={19,22}
    assert all(int(x["grade"])==8 and int(x["unit_number"])==2
               and x["graph"]=="urn:alphamini:kb-v3:source:"+book.source_sha256
               and anchors[(int(x["page"]),x["block"])]==x["label"] for x in rows)
    assert any(int(x["page"])==22 and x["label"]=="Comparative adverbs" for x in rows)


@pytest.mark.parametrize("target",["nlp","robot"])
def test_real_missing_grammar_has_no_unrelated_source(live,target):
    ask=live(8,2,target=target)
    d=ask("Explain the passive voice in Unit 2.")
    assert d["route"]=="source_bound_grammar_unverified",d["answer_text"]
    assert d["intent"]=="CLARIFICATION_NEEDED"
    assert not d["evidence"]
    assert d["grade_scope"]==8 and d["unit_scope"]==2
