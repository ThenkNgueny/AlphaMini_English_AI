"""Contextual lexical requests bind the latest physically verified Wordlist record.

Tests use the registered source and a disposable SQLite database. Generation
is stubbed only in deterministic tests; live model is separately exercised.
"""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.question_answering import learner_grounded_followup_v1 as f
from src.question_answering import learner_composed_qa_v1 as composed
from src.question_answering.source_scoped_learning_v1 import LearningRequest, collect
from src.rag.kb_adapter import KBDataReader


@pytest.mark.parametrize("question,kind", [
    ("Give an English example using that word. Do not translate the example.", "example"),
    ("Give me a fresh English sentence using the word we just discussed. Don’t give a Vietnamese translation.", "example"),
    ("Dùng từ đó tạo một câu tiếng Anh khác.", "example"),
    ("Đặt câu với từ vừa học.", "example"),
    ("Which of the two words means con đường?", "meaning_selection"),
    ("Which of these words is con đường?", "meaning_selection"),
    ("Which of these means con đường?", "meaning_selection"),
    ("Which one means con đường?", "meaning_selection"),
    ("Which word above translates to con đường?", "meaning_selection"),
    ("Please use the same word in another English sentence.", "example"),
    ("Trong các từ trên, từ nào có nghĩa là con đường?", "meaning_selection"),
])
def test_relative_requests_are_generalized(question,kind):
    assert f._reference_intent(question)[0] == kind


def test_explicit_new_scope_not_inherited():
    assert f._reference_intent("Give an example using that word from Grade 5 Unit 2.") is None
    assert f._reference_intent("Tell me what the word book means in grade 1.") is None
    ans,mem,rows,called=f.lexical_followup("Which of these words is con đường?",None,True)
    assert not rows and not called and "từ nào" in ans


def test_meaning_selection_matches_whole_verified_sense_not_substring():
    assert f._gloss_matches("con đường, đường phố","con đường")
    assert f._gloss_matches("con đường, đường phố","đường phố")
    assert not f._gloss_matches("con đường, đường phố","con")
    assert not f._gloss_matches(None,"con đường")


@pytest.fixture(scope="module")
def actual_rows():
    rows,_=collect(LearningRequest("vocab",4,2,11,True,True),KBDataReader())
    return [dict(r,unit_number="11") for r in rows if r.get("word") in {"live","road"}]


def test_hidden_facet_is_context_only_and_scope_rebinds(actual_rows):
    req=composed.parse("Cho em meaning của live và IPA của road. Cho mỗi từ một ví dụ tiếng Anh.",4)
    assert req
    inner=[]
    answer,public,error=composed.answer(req,KBDataReader(),grounded_rows=inner)
    assert not error
    road=next(r for r in public if r.get("word")=="road")
    assert "meaning" not in road and "con đường" not in answer
    memory=f.make_lexical_memory(inner)
    exact=next(x for x in memory["items"] if x["word"]=="road")
    assert f._gloss_matches(exact["meaning"],"con đường")
    earlier=[{"role":"user","content":"..."},
             {"role":"assistant","meta":{"intent":"LEARNER_COMPOSED_QA","grounded_lexical_memory":memory}}]
    restored=f.restore_lexical_memory(earlier,grade=4)
    assert restored
    assert f.restore_lexical_memory(earlier,grade=3) is None
    assert f.restore_lexical_memory(earlier,grade=4,unit=1) is None
    answer,new,rows,called=f.lexical_followup("Which of these words is con đường?",restored,True)
    assert answer.startswith("**road**") and new["selected_word"]=="road"
    assert rows[0]["word"]=="road" and "pronunciation" not in rows[0]
    assert not called
    # A later unrelated successful answer is a topic boundary.
    unrelated=earlier+[{"role":"user","content":"What time is it?"},{"role":"assistant","meta":{"intent":"TUTOR_CONVERSATION"}}]
    assert f.restore_lexical_memory(unrelated,grade=4) is None


def test_old_single_entry_without_raw_word_requires_explicit_and_physical_anchor(actual_rows,monkeypatch):
    live=next(r for r in actual_rows if r["word"]=="live")
    raw={k:v for k,v in live.items() if k not in {"word","meaning","meaning_status","pronunciation","pronunciation_status","_anchors"}}
    history=[{"role":"user","content":"What does live mean in Grade 4 Unit 11, and how is it pronounced?"},
             {"role":"assistant","meta":{"intent":"GET_WORD_ENTRY","qa_context_v3":{"lexical_term":"live"},"evidence":[{"raw":raw}]}}]
    memory=f.restore_lexical_memory(history,grade=4)
    assert memory and memory["selected_word"]=="live"
    assert f.restore_lexical_memory(history,grade=5) is None
    forged=[history[0],{"role":"assistant","meta":{"intent":"GET_WORD_ENTRY","qa_context_v3":{"lexical_term":"live"},"evidence":[{"raw":dict(raw,block="no-such-block")} ]}}]
    assert f.restore_lexical_memory(forged,grade=4) is None
    seen=[]
    def new_example(words,previous=(),**kwargs):
        seen.append((list(words),list(previous),kwargs))
        i=len(seen)
        return {"live":f"I live in house number {i}."},True
    monkeypatch.setattr(f,"generate_examples",new_example)
    for question in ("Give an English example using that word. Do not translate the example.",
                     "Give me a fresh English sentence using the word we just discussed. Don’t give a Vietnamese translation."):
        answer,memory,rows,called=f.lexical_followup(question,memory,True)
        assert called and rows[0]["word"]=="live" and "meaning" not in rows[0]
        assert "I live in house" in answer and "sống" not in answer
    assert seen[1][1]==["I live in house number 1."]


def test_robot_simulator_contextual_followup_actual_sources(tmp_path,monkeypatch):
    from src.robot import education_client as edu
    from src.kb.fuseki_client import FusekiClient
    from src.web import db,routes_robot
    from src.web.app import app
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"test.sqlite")
    monkeypatch.setattr(routes_robot.s,"start_runtime",lambda:None)
    monkeypatch.setattr(routes_robot.s,"_auth_required",lambda:False)
    monkeypatch.setattr(routes_robot.s,"_education_busy",lambda *a:False)
    monkeypatch.setattr(routes_robot,"_perform_education_tts",lambda *a:pytest.fail("No hardware"))
    monkeypatch.setattr(FusekiClient,"update",lambda *a,**kw:pytest.fail("No writes"))
    monkeypatch.setattr(FusekiClient,"upload_turtle",lambda *a,**kw:pytest.fail("No writes"))
    # The lesson's true words/glosses still come from the current registered
    # PDF datasets; stub only original sentence generation for reproducibility.
    def generate(words,previous=(),**kwargs):
        return {w:(f"I see a {w}." if not previous else f"We see a {w}.") for w in words},True
    monkeypatch.setattr(f,"generate_examples",generate)
    session=edu.Session(require_lesson_scope=True)
    monkeypatch.setattr(routes_robot.s,"_education_session",lambda *a:session)
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50102)) as c:
        def core(path,body=None,timeout=60):
            r=c.post(path,json=body) if body is not None else c.get(path)
            assert r.is_success,r.text
            return r.json()
        monkeypatch.setattr(edu,"request",core)
        scope=c.post("/api/robot/education/configure",json=dict(robot_id="web",grade_scope=4,kb_enabled=True,rag_enabled=True,ollama_enabled=False,tutor_chat_enabled=True))
        assert scope.is_success,scope.text
        def ask(q):
            r=c.post("/api/robot/education/chat",json=dict(robot_id="web",question=q,speak=False))
            assert r.is_success,r.text
            return r.json()
        d=ask("Cho em meaning của live và IPA của road. Cho mỗi từ một ví dụ tiếng Anh.")
        assert "road" in d["answer_text"] and "con đường" not in d["answer_text"]
        d=ask("Which of these words is con đường?")
        assert "**road** nghĩa là" in d["answer_text"]
        assert not {"at","get"} & {r.get("raw",{}).get("word") for r in d.get("evidence",[])}
        d=ask("Dùng từ đó tạo một câu tiếng Anh khác.")
        assert "We see a road." in d["answer_text"]
        assert "con đường" not in d["answer_text"]


@pytest.mark.parametrize("kb,rag,mode",[(True,False,"kb_only"),(False,True,"rag_only"),(True,True,"kb_rag")])
def test_explicit_unit_preserves_selected_grade_scope_and_gloss_proof(tmp_path,monkeypatch,kb,rag,mode):
    from src.web import db
    from src.kb.fuseki_client import FusekiClient
    from src.web.app import app
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"mode.sqlite")
    monkeypatch.setattr(FusekiClient,"update",lambda *a,**kw:pytest.fail("No writes"))
    monkeypatch.setattr(FusekiClient,"upload_turtle",lambda *a,**kw:pytest.fail("No writes"))
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50103)) as c:
        base=dict(grade_scope=4,unit_scope=None,kb_enabled=kb,rag_enabled=rag,
                  ollama_enabled=False,tutor_chat_enabled=False,session_id="explicit-unit")
        r=c.post("/api/chat",json=dict(base,question="What does live mean in Grade 4 Unit 11, and how is it pronounced?"))
        assert r.is_success,r.text
        result=r.json()
        assert result["source_mode"]==mode and result["grade_scope"]==4 and result["unit_scope"] is None
        assert not result["error"] and result["intent"]=="GET_WORD_ENTRY"
        text=result["answer_text"]
        assert "sống" in text and "/lɪv/" in text and "PDF 76" in text
        assert any(
            (lambda row:row.get("word")=="live" and row.get("glossary_source")=="trang PDF 76")(
                e["raw"].get("unit_vocab_row") or e["raw"])
            for e in result["evidence"] if isinstance(e.get("raw"),dict)
        ),result["evidence"]
        # A different explicitly requested lesson may not silently return old Unit 11.
        bad=c.post("/api/chat",json=dict(base,question="What does live mean in Grade 4 Unit 10, and how is it pronounced?"))
        assert bad.is_success,bad.text
        result=bad.json()
        assert (result["error"] or result["rag_telemetry"].get("status")=="insufficient_evidence")
        assert "sống" not in result["answer_text"] and not result["evidence"]
        assert result["grade_scope"]==4 and result["unit_scope"] is None

@pytest.mark.parametrize("question,target", [
    ("Give me one English example with live and its Vietnamese translation.", "live"),
    ("Write one sentence using bike with a Vietnamese translation.", "bike"),
    ("Cho em một câu tiếng Anh với từ book và dịch sang tiếng Việt.", "book"),
])
def test_named_bilingual_practice_has_explicit_target(question,target):
    assert f._reference_intent(question)==("example_named",target)

def test_named_bilingual_practice_does_not_intercept_source_or_plural():
    assert f._reference_intent("Give three examples with live and Vietnamese translations.") is None
    assert f._reference_intent("Give one example from the textbook with live and its Vietnamese translation.") is None

def test_named_bilingual_practice_never_reuses_different_word(actual_rows,monkeypatch):
    memory=f.make_lexical_memory([r for r in actual_rows if r["word"]=="live"])
    monkeypatch.setattr(f,"generate_examples",lambda *a,**kw:pytest.fail("Wrong target must not generate"))
    response=f.lexical_followup("Give me one example with bike and its Vietnamese translation.",memory,True)
    assert response and not response[2] and "chưa xác minh" in response[0].casefold()


def test_bilingual_reviewed_example_uses_a_verified_sense_not_dictionary_gloss(actual_rows,monkeypatch):
    memory=f.make_lexical_memory([r for r in actual_rows if r["word"]=="road"])
    monkeypatch.setattr(f,"generate_examples",lambda *a,**kw:pytest.fail("Reviewed pair should be reused"))
    answer,_,rows,_=f.lexical_followup("Give one English sentence using road and its Vietnamese translation.",memory,True)
    assert rows and rows[0]["word"]=="road"
    assert "The road leads to the park." in answer
    assert "Con đường dẫn đến công viên." in answer
