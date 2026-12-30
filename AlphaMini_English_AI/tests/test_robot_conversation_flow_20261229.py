"""Robot conversation routes and VAD-boundary review, without touching hardware."""
from unittest.mock import patch
from src.web import chat_tutor_conversation_v1 as tutor
from src.robot import service as s
from src.robot.vietnamese_reply import _tutor_speech


def test_english_questions_answered_as_dialogue_not_drill_or_kb():
    for q in ("What's your name?", "How are you?", "Where are you from?", "What do you like?"):
        assert tutor.intent(q,practice_active=True)=="social",q
    for q in ("Can you give me three examples?", "What is a noun?", "Do you know about Unit 7?", "What does book mean?"):
        assert tutor.intent(q,practice_active=True) is None,q
    with patch("src.llm.manager.generate_local_json",return_value={"reply_en":"I'm ready to help you learn. How are you?"}) as generate:
        answer,trace=tutor.reply("social","How are you?",[],enabled=True)
    assert answer.startswith("I'm ready") and trace["language"]=="en"
    assert generate.call_count==1
    result={"intent":"TUTOR_CONVERSATION","route":"local_tutor_conversation","answer_text":answer,"coverage":{"tutor_mode":"social","textbook_evidence":False,"tutor_language":"en"},"evidence":[]}
    spoken,meta=_tutor_speech(result,answer)
    assert spoken==answer and meta["language"]=="en"


def test_english_question_model_unavailable_does_not_repeat_previous_drill():
    prior=[{"role":"assistant","content":"**What do you like to do after school?**"}]
    answer,trace=tutor.reply("social","Where are you from?",prior,enabled=False)
    assert "after school" not in answer and trace["language"]=="en"


def test_low_quality_script_and_cutoff_become_review_not_qa():
    assert s._assistant_low_quality_asr_reason("ლ"*21+"�")
    assert not s._assistant_low_quality_asr_reason("What's your name?")
    info={"asr_diagnostics":{"capture_phase":"question","vad_end_gap_ms":30}}
    with patch.object(s,"_assistant_status",return_value=info):
        assert "recording boundary" in s._assistant_asr_review_reason("test","What is your")
    info["asr_diagnostics"]["vad_end_gap_ms"]=450
    with patch.object(s,"_assistant_status",return_value=info):
        assert not s._assistant_asr_review_reason("test","What's your name?")


def test_social_variants_and_source_boundaries():
    for q in ("Hi AlphaMini!", "Hello, how are you?", "My name is Minh.", "What's my name?", "Thank you so much", "Bạn tên gì vậy?"):
        assert tutor.intent(q,practice_active=True)=="social",q
    for q in ("Hello, explain noun clauses","Hello, Unit 7 lớp 4 học gì?","Can you give me three examples?"):
        assert tutor.intent(q,practice_active=True) is None,q

def test_model_identity_and_grounded_fallback():
    with patch("src.llm.manager.generate_local_json",return_value={"reply_en":"My name is AlphaMini."}) as model:
        ans,trace=tutor.reply("social","What's your name?",[],enabled=True)
    assert model.call_count==1 and trace["called"] and trace["used"] and ans=="My name is AlphaMini."
    with patch("src.llm.manager.generate_local_json",return_value={"reply_en":"I am from Vietnam."}):
        ans,trace=tutor.reply("social","Where are you from?",[],enabled=True)
    assert trace["called"] and not trace["used"] and "Vietnam" not in ans

def test_stale_reply_retries_and_answers_new_question():
    prior=[{"role":"user","content":"Mình muốn luyện nói tiếng Anh."},
           {"role":"assistant","content":"What do you like to do after school?"}]
    with patch("src.llm.manager.generate_local_json",side_effect=[
        {"reply_en":"What do you like to do after school?"},
        {"reply_en":"My name is AlphaMini."}]) as gen:
        answer,trace=tutor.reply("social","What's your name?",prior,enabled=True)
    assert answer=="My name is AlphaMini." and trace["used"] and gen.call_count==2


def test_english_intro_with_vietnamese_name_keeps_english():
    assert tutor._dialogue_language("My name is Minh.",[])=="en"
    assert tutor._dialogue_language("My name is Nguyễn.",[])=="en"
    assert tutor._dialogue_language("Mình tên Minh.",[])=="vi"

def test_learner_english_missing_auxiliary_preserves_meaning_and_calls_model():
    for q in ("what your name", "what ur name", "what you name", "what is you name", "your name", "whats your name"):
        assert tutor.intent(q)=="social",q
        with patch("src.llm.manager.generate_local_json",return_value={"reply_en":"My name is AlphaMini."}) as model:
            text,trace=tutor.reply("social",q,[],enabled=True)
        assert model.call_count==1 and trace["used"] and trace["language"]=="en"
        assert "AlphaMini" in text
    for q in ("how u", "how you doing", "how old you", "where u from", "what you like"):
        assert tutor.intent(q)=="social",q
    for q in ("what your name Unit 4", "What word mean book", "Where you find PDF page 5?"):
        assert tutor.intent(q) is None,q

def test_tutor_enabled_independent_of_textbook_ollama_switch():
    from src.robot.education_client import normalize_scope
    scope=normalize_scope({"all_grades":True,"ollama_enabled":False})
    assert scope["tutor_chat_enabled"] is True and scope["ollama_enabled"] is False
    explicitly_off=normalize_scope({"all_grades":True,"ollama_enabled":False,"tutor_chat_enabled":False})
    assert explicitly_off["tutor_chat_enabled"] is False
    text,trace=tutor.reply("social","what your name",[],enabled=False)
    assert "AlphaMini" in text and not trace["called"]


def test_tutor_model_output_basic_subject_agreement():
    with patch("src.llm.manager.generate_local_json",return_value={"reply_en":"I is a robot tutor and have no human hometown."}):
        answer,trace=tutor.reply("social","where u from",[],enabled=True)
    assert answer.startswith("I am a robot tutor") and trace["used"]
