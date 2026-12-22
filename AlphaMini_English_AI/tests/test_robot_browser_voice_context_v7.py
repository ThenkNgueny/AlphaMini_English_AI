"""Robot Chat browser: one current documented lexical referent, no hardware."""
import pytest
from fastapi.testclient import TestClient
from src.robot import education_client,voice_runtime
from src.robot.browser_voice_context_v7 import spoken_reference, _bound_word
from src.web import db,routes_robot
from src.web.app import app

URL="/api/robot/education/browser-transcript"
PCM={"Content-Type":"application/x-alphamini-pcm"}

@pytest.mark.parametrize("utterance,facet",[
    ("Từ đó đọc thế nào ạ?","pronunciation"),("Phiên âm của nó là gì?","pronunciation"),
    ("Rồi phát âm từ ấy như thế nào?","pronunciation"),("Nó độc thế nào vậy ạ?","pronunciation"),
    ("Thế nghĩa của từ vừa hỏi là gì?","meaning"),("Từ ấy có nghĩa gì?","meaning"),
    ("Cách dùng của từ vừa tra?","usage"),("Đặt một câu với từ đó.","usage"),
    ("Đọc thế nào ạ?",""),("Độc thế nào ạ?",""),
    ("Từ teacher đọc thế nào?",""),("Nó đọc thế nào, từ teacher?",""),
    ("Từ đó đọc thế nào ở Unit 2?",""),("Nó đọc thế nào, rồi đến book?",""),
    ("Từ đó được dùng trong bài tập nào?",""),("Học từ vựng lớp 1.",""),
])
def test_explicit_referent_only(utterance,facet):
    assert spoken_reference(utterance)==facet

@pytest.fixture
def robot(tmp_path,monkeypatch):
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"voice-context.sqlite")
    monkeypatch.setattr(routes_robot.s,"start_runtime",lambda *a,**k:None)
    monkeypatch.setattr(routes_robot.s,"_auth_required",lambda *a,**k:False)
    monkeypatch.setattr(routes_robot.s,"_education_busy",lambda *a,**k:False)
    robot=education_client.Session(require_lesson_scope=True)
    monkeypatch.setattr(routes_robot.s,"_education_session",lambda *a,**k:robot)
    monkeypatch.setattr(routes_robot,"_perform_education_tts",lambda *a,**k:pytest.fail("no hardware"))
    state={"text":"Từ đó đọc thế nào ạ?","action":None}
    def decoder(audio,hints="",**kw):
        action=state.get("action")
        if action:action()
        return dict(ok=True,text=state["text"],language="vi")
    monkeypatch.setattr(voice_runtime,"transcribe_browser_pcm",decoder)
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50100)) as c:
        def config(**updates):
            opts=dict(robot_id="web",grade_scope=1,unit_scope=1,kb_enabled=True,rag_enabled=True,ollama_enabled=False)
            r=c.post("/api/robot/education/configure",json=dict(opts,**updates))
            assert r.status_code==200,r.text
        def ask(q):
            r=c.post("/api/robot/education/chat",json=dict(robot_id="web",question=q,speak=False))
            assert r.status_code==200,r.text
            return r.json()
        def preview(text,state_action=None):
            state.update(text=text,action=state_action)
            r=c.post(URL,content=bytes(6400),headers=PCM)
            assert r.status_code==200,r.text
            return r.json()
        config()
        yield robot,config,ask,preview

def test_browser_preview_uses_last_source_verified_term_and_does_not_write_history(robot):
    book,config,ask,preview=robot
    first=ask("Từ bike nghĩa là gì?")
    assert "xe đạp" in first["answer_text"],first
    before=db.list_recent_chat_messages(book.sid)
    value=preview("Từ đó đọc thế nào ạ?")
    assert value["text"]=="Từ đó đọc thế nào ạ?" and value["review_required"] is True
    ref=value["voice_reference"]
    assert ref["state"]=="verified" and ref["word"]=="bike" and ref["unit"]==1
    assert db.list_recent_chat_messages(book.sid)==before
    second=ask(ref["suggested_text"])
    assert "/baɪk/" in second["answer_text"] and second["evidence"],second
    assert "quả bóng" in ask("Từ ball nghĩa là gì?")["answer_text"]
    ref=preview("Nó có nghĩa gì?")["voice_reference"]
    assert ref["word"]=="ball" and ref["facet"]=="meaning"

def test_no_reference_without_last_verified_answer_or_with_a_new_explicit_head(robot):
    book,config,ask,preview=robot
    assert preview("Từ đó đọc thế nào ạ?")["voice_reference"]["state"]=="needs_word"
    assert "xe đạp" in ask("Từ bike nghĩa là gì?")["answer_text"]
    assert "voice_reference" not in preview("Từ ball đọc thế nào?")
    assert "voice_reference" not in preview("Độc thế nào ạ?")
    assert ask("Lấy từ vựng Unit 1 lớp 1")["evidence"]
    assert preview("Phiên âm của nó là gì?")["voice_reference"]["state"]=="needs_word"

@pytest.mark.parametrize("changed",[
    {"unit_scope":2},{"grade_scope":3},{"rag_enabled":False},
    {"grade_scope":None,"unit_scope":None,"all_grades":True},
])
def test_no_old_word_after_changing_scope_or_source_mode(robot,changed):
    book,config,ask,preview=robot
    assert "xe đạp" in ask("Từ bike nghĩa là gì?")["answer_text"]
    config(**changed)
    v=preview("Từ đó đọc thế nào ạ?")
    assert v["voice_reference"]["state"]=="needs_word" and "word" not in v["voice_reference"]

def test_prediction_is_invalidated_when_conversation_changes_during_whisper(robot):
    book,config,ask,preview=robot
    assert "xe đạp" in ask("Từ bike nghĩa là gì?")["answer_text"]
    old=book.sid
    r=preview("Từ đó đọc thế nào ạ?",book.reset)
    assert book.sid!=old
    assert r["voice_reference"]["state"]=="needs_word"
    assert not db.list_recent_chat_messages(book.sid)

def test_prediction_is_invalidated_when_another_turn_arrives_during_whisper(robot):
    book,config,ask,preview=robot
    assert "xe đạp" in ask("Từ bike nghĩa là gì?")["answer_text"]
    def other_turn():
        db.append_chat_message(book.sid,role="user",content="Cho em hỏi bài khác")
    result=preview("Từ đó đọc thế nào?",other_turn)
    assert result["voice_reference"]["state"]=="needs_word"
    assert db.list_recent_chat_messages(book.sid)[-1]["role"]=="user"


def test_one_simple_thanks_does_not_erase_the_word_but_new_practice_does(robot):
    book,config,ask,preview=robot
    assert "xe đạp" in ask("Từ bike nghĩa là gì?")["answer_text"]
    last=db.list_recent_chat_messages(book.sid)[-1]["meta"]
    meta={k:last.get(k) for k in ("dataset","graph","grade_scope","unit_scope","source_mode")}
    meta.update(intent="TUTOR_CONVERSATION",route="local_tutor_conversation",evidence=[])
    db.append_chat_message(book.sid,role="user",content="Dạ cảm ơn ạ")
    db.append_chat_message(book.sid,role="assistant",content="Không có gì!",meta=meta)
    assert preview("Từ vừa học đọc thế nào?")["voice_reference"]["word"]=="bike"
    db.append_chat_message(book.sid,role="user",content="Em muốn luyện giao tiếp")
    db.append_chat_message(book.sid,role="assistant",content="Hãy giới thiệu bản thân.",meta=meta)
    assert preview("Từ đó đọc thế nào?")["voice_reference"]["state"]=="needs_word"

def test_grade_word_or_graph_proof_cannot_be_replaced_by_assistant_prose():
    from src.kb.publication_guard import PRODUCTION_DATASET
    scope=dict(grade_scope=1,unit_scope=1,kb_enabled=True,rag_enabled=True)
    message={"role":"assistant","content":"bike","meta":{
       "dataset":PRODUCTION_DATASET,"graph":None,"source_mode":"kb_rag","grade_scope":1,"unit_scope":1,
       "intent":"GET_WORD_MEANING","qa_context_v3":{"lexical_term":"bike"},
       "evidence":[{"raw":{"word":"bike","grade":3,"volume":1,"unit_number":1,"graph":"fake"}}],
    }}
    assert not _bound_word(message,scope,anchor=lambda x:x)
    message["meta"]["evidence"][0]["raw"]["grade"]=1
    assert not _bound_word(message,scope,anchor=lambda x:None)
    message["meta"]["evidence"][0]["raw"]["word"]="book"
    assert not _bound_word(message,scope,anchor=lambda x:x)

def test_listing_does_not_choose_a_word_but_an_explicit_ordinal_can(robot):
    book,config,ask,preview=robot
    assert ask("Lấy từ vựng Unit 1 lớp 1")["evidence"]
    assert preview("Cách đọc của từ đó?")["voice_reference"]["state"]=="needs_word"
    result=ask("Từ thứ 2 là gì?")
    assert result["route"]=="source_vocab_ordinal_followup",result
    ref=preview("Cho ví dụ với từ vừa học?")["voice_reference"]
    assert ref["word"]=="bike" and ref["facet"]=="usage"
    answer=ask(ref["suggested_text"])
    assert answer["evidence"] and "bike" in answer["answer_text"].casefold() and not answer.get("error"),answer


def test_noisy_reference_offers_only_confirmation_instead_of_bound_draft(robot):
    book,config,ask,preview=robot
    assert "quả bóng" in ask("Từ ball nghĩa là gì?")["answer_text"]
    r=preview("Tụi ấy có nghĩa gì?")
    assert r["text"]=="Tụi ấy có nghĩa gì?"
    assert r["voice_reference"]["state"]=="confirm" and r["voice_reference"]["word"]=="ball"
    assert not preview("Tụi ấy có nghĩa gì, em muốn hỏi từ bike?").get("voice_reference")
    config(unit_scope=2)
    r=preview("Tự đối độc trí nào ạ?")
    assert r["voice_reference"]["state"]=="needs_word" and "word" not in r["voice_reference"]
