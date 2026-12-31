"""Focused source-scoped grammar Q&A: no fabricated textbook citations."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import uuid
import pytest
from fastapi.testclient import TestClient
from src.web.app import app
from src.web import db,routes_robot
from src.robot import education_client
from src.question_answering.source_grammar_focus_v1 import concept,lookup,lookup_any

@pytest.mark.parametrize('query,slug',[
    ('Câu ghép là gì?','compound_sentences'),
    ('Giải thích câu ghép, cấu trúc và ví dụ','compound_sentences'),
    ('Câu đơn là gì?','simple_sentences'),
    ('Mệnh đề quan hệ là gì?','relative_clauses'),
    ('Should là gì?', 'should_advice'),
    ('What is a perfect gerund?', 'perfect_gerund'),
    ('Từ để hỏi + to-infinitive là gì?', 'wh_to_infinitive'),
    ('Unit 7 lớp 6 học gì?',None),
])
def test_grammar_concept_request_not_a_generic_syllabus(query,slug):
    assert concept(query)==slug

def test_original_textbook_verified_compound_but_not_compound_noun():
    row=lookup('Câu ghép là gì?',grade=6,unit=7)
    assert row and len(row['proofs'])>=2
    assert '**Cấu trúc:**' in row['answer'] and 'Ví dụ tự đặt' in row['answer']
    assert lookup('Câu ghép là gì?',grade=11,unit=10) is None
    assert lookup('Câu ghép là gì?',grade=6,unit=7,graph='urn:alphamini:kb-v3:source:'+'f'*64) is None

def test_lookup_all_grade_is_revalidated_against_physical_source():
    assert lookup_any('Câu ghép là gì?')['grade']==6
    assert lookup_any('Câu ghép là gì?',grade=8)['grade']==8
    assert lookup_any('Câu ghép là gì?',grade=3) is None
    assert lookup_any('Câu ghép là gì?',grade=6,unit=6) is None

@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(db,'DEFAULT_DB_PATH',tmp_path/'chat.sqlite')
    monkeypatch.setattr(routes_robot.s,'start_runtime',lambda:None)
    monkeypatch.setattr(routes_robot.s,'_education_busy',lambda _id:False)
    monkeypatch.setattr(routes_robot.s,'_education_session',lambda _id:education_client.Session(require_lesson_scope=True))
    with TestClient(app,base_url='http://127.0.0.1:8000',client=('127.0.0.1',50100)) as c:
        yield c

@pytest.mark.parametrize('grade,unit,mode',[
    (6,7,'kb'),(6,7,'rag'),(6,7,'hybrid'),
    (8,None,'hybrid'),(None,None,'hybrid'),
])
def test_concept_chat_both_scope_modes(client,grade,unit,mode):
    kb=mode!='rag';rag=mode!='kb'
    response=client.post('/api/chat',json={'session_id':uuid.uuid4().hex,
        'question':'Câu ghép là gì?','grade_scope':grade,'unit_scope':unit,
        'kb_enabled':kb,'rag_enabled':rag,'ollama_enabled':False,'use_qwen3':False})
    assert response.status_code==200,response.text
    obj=response.json()
    assert obj['route']=='source_bound_grammar_explanation',obj
    assert '**Cấu trúc:**' in obj['answer_text']
    assert obj['evidence']
    assert all((e.get('raw') or {}).get('graph','').startswith('urn:alphamini:kb-v3:source:') for e in obj['evidence'])
    assert obj['coverage']['teacher_gold_approved'] is False

def test_other_grade_does_not_silently_override_selected_grade(client):
    r=client.post('/api/chat',json={'question':'Câu ghép lớp 8 là gì?',
        'grade_scope':6,'unit_scope':7,'kb_enabled':True,'rag_enabled':True,'ollama_enabled':False})
    assert r.status_code==200
    assert r.json().get('route')!='source_bound_grammar_explanation'

@pytest.mark.parametrize("question,grade,unit,required",[
    ("Should là gì?",6,6,"You should rest"),
    ("Từ để hỏi + to-infinitive là gì?",9,1,"I don't know what to do"),
    ("What is a perfect gerund?",11,7,"having arrived late"),
])
def test_direct_questions_use_new_verified_topics(client,question,grade,unit,required):
    response=client.post('/api/chat',json={'session_id':uuid.uuid4().hex,
        'question':question,'grade_scope':grade,'unit_scope':unit,
        'kb_enabled':True,'rag_enabled':True,'ollama_enabled':False,'use_qwen3':False})
    assert response.status_code==200,response.text
    result=response.json()
    assert result['route']=='source_bound_grammar_explanation',result
    assert required in result['answer_text']
    assert result['evidence']
    assert result['coverage']['teacher_gold_approved'] is False


@pytest.mark.parametrize("mode",["kb","rag","hybrid"])
@pytest.mark.parametrize("question",[
    "Explain comparative adjectives and comparative adverbs in Grade 8 Unit 2.",
    "Explain comparative adverbs and adjectives in Grade 8 Unit 2.",
])
def test_coordinated_comparative_topics_without_compare_keyword(client,mode,question):
    r=client.post("/api/chat",json={"session_id":uuid.uuid4().hex,"question":question,
        "grade_scope":8,"unit_scope":2,"kb_enabled":mode!="rag","rag_enabled":mode!="kb","ollama_enabled":False})
    assert r.status_code==200
    d=r.json()
    assert d["route"]=="source_bound_grammar_explanation" and d["evidence"],d
    assert "Tính từ" in d["answer_text"] and "Trạng từ" in d["answer_text"]
    assert all(str(e["raw"]["grade"])=="8" and str(e["raw"]["unit_number"])=="2" for e in d["evidence"])
