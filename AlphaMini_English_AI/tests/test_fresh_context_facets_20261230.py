"""Regression cases for generic bilingual recall, facets and source practice."""
from src.web.chat_tutor_conversation_v1 import (
    _recall_fields, recall_facts, _introduced_name,
    personal_recall_history, _identity_subject, _fold,
)
from src.question_answering.learner_composed_qa_v1 import _ordered_facets,parse
from src.question_answering.learner_grounded_followup_v1 import _reference_intent
from src.web.chat_practice_state_v1 import _NEXT,_ANSWER,_exercise_for,_exercise_prompt

def test_personal_imperative_multiple_fields_without_hallucination():
    q="Please remind me of my name, where I live, and what activity I like."
    assert set(_recall_fields(q))=={"learner_name","learner_location","learner_preference"}
    assert recall_facts(q,[])=={}

def test_personal_move_and_other_person_are_distinct():
    messages=[]
    for text in ["Hey! I'm An. I live in Ha Noi. My sister likes music.","Actually, I moved to Hue, not Ha Noi."]:
        messages.extend([{"role":"user","content":text},{"role":"assistant","meta":{"intent":"TUTOR_CONVERSATION","evidence":[]}}])
    recent=personal_recall_history(messages)
    assert recall_facts("Mình đang sống ở đâu? Chị mình thích làm gì?",recent)=={"learner_location":"Hue","sister_preference":"music"}

def test_implicit_name_requires_proper_name_and_does_not_capture_feelings():
    assert _introduced_name("Hello, I'm Lan Anh.")=="Lan Anh"
    assert _introduced_name("I'm happy.") is None
    assert _introduced_name("I'm twenty years old.") is None
    assert _introduced_name("I'm from Da Nang.") is None

def test_textbook_title_not_personal_recall_and_bilingual_identity():
    assert _recall_fields("Tell me the name of Unit 3 and vocabulary I should study.")==[]
    assert _identity_subject(_fold("Cảm ơn nhé. What's your name?"))=="name"

def test_per_word_english_exclusions_do_not_become_new_words():
    req=parse("Give only the meaning of board and only the IPA of cool. No pronunciation of board, no meaning of cool.",5)
    assert req.facets==(("board",True,False),("cool",False,True))

def test_all_word_followups_and_other_gloss_pronunciation():
    assert _reference_intent("Write two new English sentences for each of those two words. Don't translate.")==("example_each",2)
    current="Cho em meaning của live và IPA của road. Cho mỗi từ một ví dụ tiếng Anh."
    assert _reference_intent(current) is None
    assert parse(current,4).words==("live","road")
    result=_reference_intent("Còn từ ban đầu có nghĩa là sống thì phát âm sao? Không cần ví dụ.")
    assert result==("pronunciation_selection","song")

def test_quantity_and_explicit_scope_for_unit_bundle():
    req=parse("Cho em đúng 2 từ vựng trong Unit này và 1 mẫu câu có nguồn, không lấy bài khác.",5,11)
    assert (req.kind,req.units,req.vocab_count,req.pattern_count)==("unit_bundle",(11,),2,1)
    assert parse("Cho em 2 từ vựng Unit 10 và 1 mẫu câu.",5,11) is None

def test_explicit_source_unit_title_and_practice_question():
    req=parse("What is the title of Unit 8 and what grammar do we learn? Give one practice question without the answer.",4,8)
    assert req.kind=="unit_quiz" and req.title
    assert parse("What is the title of Unit 7 and grammar?",4,8) is None

def test_wh_infinitive_cloze_specific_prompt_and_generic_next_reveal():
    blank,key,base=_exercise_for("wh_to_infinitive",0)
    assert "___" in blank and key not in blank
    assert "question word + to-infinitive" in _exercise_prompt("wh_to_infinitive",0,"en",blank,base)
    assert _NEXT.fullmatch("give me another question about the same structure but no answer")
    assert _ANSWER.fullmatch("i have no idea please show the answer")
