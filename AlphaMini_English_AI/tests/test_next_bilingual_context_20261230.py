"""New QA regression variants and robot speech: no cross-scope or source leaks."""
import re,json
from pathlib import Path
from copy import deepcopy
import pytest
from src.question_answering.learning_selection_v1 import parse_selection
from src.question_answering.source_unit_title_focus_v1 import is_title_only
from src.question_answering.source_grammar_focus_v1 import requested_facets
from src.question_answering.learner_composed_qa_v1 import parse
from src.question_answering.learner_grounded_followup_v1 import _reference_intent, lexical_followup
from src.web.chat_tutor_conversation_v1 import _asks_followup_question
from src.robot.source_speech_v1 import grounded_parts,scope_parts
from src.question_answering.source_reviewed_pattern_v1 import records
from src.rag.kb_adapter import KBDataReader

@pytest.mark.parametrize("q,g", [("Can we study Grade 5 only?",5),("Could we learn Grade 10?",10),("May we study Grade 7?",7)])
def test_inclusive_grade_selection(q,g):assert parse_selection(q).grade==g

@pytest.mark.parametrize("q",["What can we study in Grade 5?","What is Grade 7 Unit 3 about?"])
def test_not_scope_change(q):assert parse_selection(q) is None

def test_title_with_grade_first():
 assert is_title_only("What is Grade 5 Unit 9 called?")
 assert not is_title_only("What is Grade 5 Unit 9 called and what grammar does it teach?")

def test_positive_emphasis_not_negation():
 f=requested_facets("Cho đúng hai cặp ví dụ Anh–Việt, giải thích từng cặp.")
 assert f["translation"] and f["reason"]
 f=requested_facets("Đừng dịch nghĩa tiếng Việt.")
 assert not f["translation"]

@pytest.mark.parametrize("q",["What about its IPA?","Tell me its pronunciation","Còn phiên âm của từ đó?"])
def test_pronoun_facet(q):assert _reference_intent(q)==("selected_pronunciation",None)

def test_new_explicit_single_word_turn():
 r=parse("What is the Vietnamese meaning of cat?")
 assert r.words==("cat",) and r.facets==(("cat",True,False),)

def test_followup_action():
 assert _asks_followup_question("Correct my sentence then ask a related English question.")
 assert not _asks_followup_question("Correct my sentence but don't ask a question.")

def test_scope_voice():
 assert scope_parts({"intent":"LEARNING_SCOPE_STATUS","route":"learning_scope_status","rows":[],"evidence":[]},"Em đang học Lớp 4, Unit 2.")
 assert not scope_parts({"intent":"LEARNING_SCOPE_STATUS","route":"fake","rows":[],"evidence":[]},"Em đang học Lớp 4, Unit 2.")

@pytest.fixture(scope="module")
def source_response():
 r=KBDataReader();p=records()[0];b=r.registered_source(p["grade"],p["volume"]);g=p["grade"];v=p["volume"];u=p["unit"]
 profile=json.loads((r.profiles_root/b.source_sha256/f"unit-{u:02d}.json").read_text("utf8"));title=profile["title"];graph=profile["source_graph"]
 ref=profile["topic"]["evidence"][0];pages={int(pg["page_number"]):pg for pg in r._dataset(b)["pages"]}
 raw=next(x["normalized_text"] for x in pages[int(ref["page"])]["blocks"] if x["block_id"]==ref["block"])
 common=dict(graph=graph,grade=str(g),volume=str(v),unit_number=str(u),source_type="verified_source_block")
 title_row=dict(common,kind="unit_title_source",label=raw,block=ref["block"],page=str(ref["page"]),unit_title=title)
 example=dict(common,kind="usage_example",label=p["source_text"],display_label=p["source_text"],block=p["block_id"],page=str(p["page"]),sentence_origin="source_pdf",sentence_form=p["form"])
 rows=[title_row,example];answer=f"Unit {u} – {title}. Câu tiếng Anh có nguồn: {p['source_text']}"
 return dict(intent="UNIT_MULTI_FACT",route="kb_rag",grade_scope=g,unit_scope=u,evidence=[dict(subject=x["block"],object=x["label"],raw=x) for x in rows],rows=rows),answer

def test_reads_both_title_and_pattern(source_response):
 r,display=source_response
 out=grounded_parts(r,display)
 text=" ".join(x["text"] for x in out)
 assert "Life stories we admire" in text and "What are his or her achievements?" in text and "/" not in text
@pytest.mark.parametrize("fault",["wrong_unit","wrong_graph","fake_block","missing_row","wrong_display"])
def test_fail_closed(source_response,fault):
 r,display=deepcopy(source_response)
 if fault=="wrong_unit":r["evidence"][1]["raw"]["unit_number"]="2"
 elif fault=="wrong_graph":r["evidence"][1]["raw"]["graph"]="urn:wrong"
 elif fault=="fake_block":r["evidence"][1]["raw"]["block"]="fake"
 elif fault=="missing_row":r["evidence"].pop()
 elif fault=="wrong_display":display=display.replace("What are his/her achievements?","Who is she?")
 assert not grounded_parts(r,display)

