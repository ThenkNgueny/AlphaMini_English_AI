"""Regression checks for compositional bilingual requests, not prompt-specific answers."""
import pytest
from src.question_answering.learning_selection_v1 import parse_selection
from src.question_answering.learner_composed_qa_v1 import parse
from src.question_answering.source_grammar_focus_v1 import requested_facets
from src.question_answering.learner_grounded_followup_v1 import _reference_intent
from src.web.chat_tutor_conversation_v1 import _recall_fields,past_simple_correction,_learner_sentence,activity_request
@pytest.mark.parametrize("q,g,u",[
 ("Let's learn Grade 8 only.",8,None),
 ("Okay, switch to Grade 6, Unit 3.",6,3),
 ("Study Grade 2.",2,None),
])
def test_scope_commands(q,g,u):
 s=parse_selection(q);assert (s.grade,s.unit)==(g,u)
@pytest.mark.parametrize("q",["What does Grade 8 teach?","Okay, what is Unit 3 Grade 6 about?"])
def test_questions_do_not_switch(q):assert parse_selection(q) is None
@pytest.mark.parametrize("q",[
 "Explain reported questions and give me one exercise without showing the answer.",
 "Compare reported statements and reported questions, then ask me one question without revealing the answer.",
])
def test_grammar_then_exercise(q):assert requested_facets(q)["cloze"]
def test_negative_exercise():assert not requested_facets("Explain reported speech. Do not give me a cloze.")["cloze"]
def test_independent_subjects():assert _recall_fields("Where do I live now, và anh mình thích làm gì?")==["learner_location","brother_preference"]
def test_coordinated_words_without_grade():
 r=parse("Tell me the Vietnamese meaning of apple and banana.")
 assert r.grade is None and r.words==("apple","banana") and r.facets==( ("apple",True,False),("banana",True,False))
def test_ordinal_facets():assert _reference_intent("Now give me the IPA of the third word.") == ("ordinal_pronunciation",3)
def test_different_past_sentence():
 r=past_simple_correction("Last week I eat lunch with my friend, but he doesn't bring water.")
 assert r and r[0]=="Last week I ate lunch with my friend, but he didn't bring water."
def test_no_past_marker():assert past_simple_correction("I eat lunch and she doesn't bring water.") is None
def test_correct_prefix():assert _learner_sentence("Yesterday I eat an apple. Please correct my sentence and ask me one question.",[])=="Yesterday I eat an apple."
def test_related_practice():assert activity_request("Ask me one simple question in English about school.")=="practice"
def test_pattern_request():
 r=parse("Give me three sentence patterns from this unit and explain them in Vietnamese.",grade=6,unit=3)
 assert r.kind=="pattern_explanation" and r.pattern_count==3 and r.units==(3,)

