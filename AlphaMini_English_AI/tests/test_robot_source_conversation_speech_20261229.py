"""Signed, scope-bound bilingual speech from the same Core response."""
from copy import deepcopy
import pytest
from fastapi import HTTPException
from src.robot.chat_presentation import speech_projection
from src.web.routes_robot import _speech_proof
from src.robot.study_policy_v1 import speech_payload

SHA="a"*64
GRAPH="urn:alphamini:kb-v3:source:"+SHA

def proof(kind,idx=1,word="",meaning="",**kwargs):
    block=f"d{SHA[:24]}-p0076-b{idx:04}"
    row={"graph":GRAPH,"grade":"4","volume":"2","unit_number":"11",
         "page":"76","block":block,"label":word,"display_label":word,"kind":kind,
         "word":word,"meaning":meaning,"meaning_status":"pdf_wordlist_checked_not_gold",**kwargs}
    return {"subject":block,"predicate":kind,"object":row["label"],"raw":row}

def result(text, intent="LEARNER_COMPOSED_QA",route="learner_composed_qa",evidence=None,**extra):
    return {"answer_text":text,"intent":intent,"route":route,"error":None,
            "grade_scope":4,"unit_scope":11,"evidence":evidence or [],**extra}

def verified(r):
    displayed,spoken,t=speech_projection(r)
    _speech_proof(spoken,t)
    return displayed,spoken,t

def test_mixed_facts_pronunciation_and_examples_keep_requested_facets():
    r=result("- **river · Unit 11:** dòng sông. Nguồn: lớp 4, tập 2, trang PDF 76.\n"
             "- **school · Unit 11:** IPA /skuːl/. Nguồn: lớp 4, tập 2, trang PDF 76.\n\n"
             "**Ví dụ tự tạo bằng AI (không trích nguyên văn sách):**\n"
             "- river: The river is wide.\n- school: I walk to school.",
             evidence=[proof("vocabulary",word="river",meaning="dòng sông"),proof("vocabulary",2,word="school",meaning="trường học")])
    _,spoken,t=verified(r)
    assert "river. Nghĩa là dòng sông." in spoken
    assert "school." in spoken and "trường học" not in spoken
    assert "Ví dụ luyện tập tự đặt." in spoken and "I walk to school." in spoken
    assert "PDF" not in spoken and "/skuːl/" not in spoken
    assert t["language"]=="mixed" and {s["language"] for s in t["speech_segments"]}=={"en","vi"}
    assert " ".join(s["text"] for s in t["speech_segments"])==spoken
    public=speech_payload({"spoken_text":spoken,"spoken_telemetry":t})
    assert public["spoken_telemetry"] == {"language":"mixed","speech_segments":t["speech_segments"]}
    assert "source_count" not in public["spoken_telemetry"]

@pytest.mark.parametrize("field,value",[("grade","5"),("unit_number","10"),("page","77"),("block","dnotproof"),("graph","urn:fake")])
def test_malformed_or_wrong_scope_source_silent(field,value):
    ev=proof("vocabulary",word="river",meaning="dòng sông")
    ev["raw"][field]=value
    r=result("- **river · Unit 11:** dòng sông.",evidence=[ev])
    assert verified(r)[1]==""

def test_false_gloss_or_unsupported_example_is_not_spoken():
    e=proof("vocabulary",word="road",meaning="con đường")
    r=result("- **road · Unit 11:** cây cầu.\n**Ví dụ tự tạo mới (không trích sách):** My dog is small.",evidence=[e])
    assert verified(r)[1]==""
    r["answer_text"]="**Ví dụ tự tạo mới (không trích sách):** The road is long."
    assert verified(r)[1]=="Ví dụ luyện tập tự đặt. The road is long."

def test_scope_prompt_spoken_without_any_knowledge_evidence():
    r=result("Em muốn chuyển sang lớp 5 hay ở lại lớp 4? Mình chưa đổi lớp nhé.",
             "CLARIFICATION_NEEDED","learning_grade_conflict")
    _,spoken,t=verified(r)
    assert "chuyển sang lớp 5" in spoken and t["source_count"]==0
    assert t["speech_policy"]=="learner_notice"
    r.update(error="robot_scope_blocked")
    assert verified(r)[1]==""

def test_unit_title_projection_only_reads_actual_title():
    text="Unit 11 – My home, lớp 4, tập 2 (PDF trang 76)."
    e=proof("source_unit_catalogue",unit_title="My home")
    _,spoken,t=verified(result(text,"GET_UNIT_TITLE","source_bound_unit_title",[e]))
    assert spoken=="Bài 11 có tên là My home."
    assert t["language"]=="mixed"

def test_grounded_grammar_explanation_is_labelled_and_spoken():
    e=proof("grammar",label="Comparative adverbs");e["predicate"]="original_pdf_grammar_topic"
    r=result("**Ngữ pháp:**\n- **Trạng từ so sánh — Khái niệm:** Dùng để so sánh cách thực hiện hành động.\n"
             "  - **Cấu trúc:** S + V + adverb + than\n  - **Ví dụ tự đặt:** She runs faster than me.\n"
             "**Nguồn chủ điểm:** PDF trang 76.","GET_GRAMMAR_EXPLANATION","source_bound_grammar_explanation",[e],
             coverage={"grammar_topic_original_pdf_verified":True,"general_explanation_not_textbook_quote":True})
    _,spoken,t=verified(r)
    assert "Dùng để so sánh cách thực hiện hành động." in spoken
    assert "Ví dụ minh họa. She runs faster than me." in spoken
    assert "PDF" not in spoken and "+" not in spoken
    assert t["language"]=="mixed"
    r["coverage"]["grammar_topic_original_pdf_verified"]=False
    assert verified(r)[1]==""

def test_exact_source_sentence_and_digest_tamper():
    e=proof("usage_example",display_label="Where do they live?",label="A: Where do they live?",sentence_origin="source_pdf")
    _,spoken,t=verified(result("1. **Where do they live?**","GET_ENGLISH_SENTENCES","kb_rag",[e]))
    assert spoken=="Where do they live?" and t["language"]=="en"
    bad=deepcopy(t);bad["speech_segments"][0]["language"]="vi"
    with pytest.raises(HTTPException):_speech_proof(spoken,bad)
    with pytest.raises(HTTPException):_speech_proof(spoken+" Bye.",t)
    bad=deepcopy(t);bad["source_count"]=0
    with pytest.raises(HTTPException):_speech_proof(spoken,bad)

def test_unsafe_technical_or_non_latin_tutor_stays_silent():
    r=result("Bạn muốn bắt đầu từ đâu呢？","TUTOR_CONVERSATION","local_tutor_conversation",
             coverage={"tutor_mode":"social","textbook_evidence":False,"tutor_language":"vi"})
    assert verified(r)[1]==""
    r=result("Your API key is secret.","CLARIFICATION_NEEDED","learning_scope_prompt")
    assert verified(r)[1]==""

def test_hybrid_word_entry_reads_verified_numbered_gloss_but_not_ipa():
    e=proof("vocabulary",word="river",meaning="dòng sông")
    nested=deepcopy(e["raw"])
    rag={"subject":GRAPH,"predicate":"RAG","object":"river","raw":{
        "source_type":"kb_canonical_source_block","source_graph":GRAPH,
        "source_sha256":SHA,"source_block_ids":[nested["block"]],"grade":4,
        "volume":2,"unit_number":11,"pdf_page":76,"unit_vocab_row":nested}}
    r=result("**Từ “river”**\n1. **river** — dòng sông — /ˈrɪvə/","GET_WORD_ENTRY","kb_rag",[e,rag])
    _,spoken,t=verified(r)
    assert spoken=="river. Nghĩa là dòng sông."
    assert t["language"]=="mixed"
    r["evidence"]=[rag]
    assert verified(r)[1]=="river. Nghĩa là dòng sông."
    r["intent"]="GET_WORD_PRONUNCIATION"
    assert verified(r)[1]=="river."
    r["intent"]="GET_WORD_ENTRY"
    r["evidence"]=[e,{**rag,"raw":{**rag["raw"],"grade":5}}]
    # Existing headword-only projection remains, but the unverified hybrid
    # evidence may never become a spoken meaning.
    assert "dòng sông" not in verified(r)[1]


def test_explicit_grammar_contrast_preserves_two_definitions_and_example_pair():
    e=proof("grammar",label="Comparative adverbs");e["predicate"]="original_pdf_grammar_topic"
    text=("**Ngữ pháp:**\n- **So sánh hơn của trạng từ — Khái niệm:** So sánh cách thức thực hiện hành động.\n"
          "**Phân biệt hai cách so sánh hơn:**\n"
          "- **Tính từ (comparative adjective):** so sánh đặc điểm của danh từ; S + be.\n"
          "- **Trạng từ (comparative adverb):** so sánh cách làm hành động; S + V.\n"
          "- **Ba cặp ví dụ tự đặt (không trích sách):**\n"
          "  1. Lan is faster than Mai. / Lan runs faster than Mai.\n"
          "**Lưu ý nguồn:** Giải thích bổ sung.\n**Nguồn chủ điểm:** PDF trang 76.")
    r=result(text,"GET_GRAMMAR_EXPLANATION","source_bound_grammar_explanation",[e],coverage={"grammar_topic_original_pdf_verified":True,"general_explanation_not_textbook_quote":True})
    _,spoken,t=verified(r)
    assert "Tính từ: so sánh đặc điểm của danh từ." in spoken
    assert "Trạng từ: so sánh cách làm hành động." in spoken
    assert "Lan is faster than Mai." in spoken and "Lan runs faster than Mai." in spoken
    assert "PDF" not in spoken and "+" not in spoken and " / " not in spoken
    assert "màn hình" in spoken and len(spoken)<=320 and t["language"]=="mixed"
    assert _speech_proof(spoken,t)
    r["coverage"]["grammar_topic_original_pdf_verified"]=False
    assert verified(r)[1]==""


def test_coach_cloze_spoken_blank_and_locale_without_answer_leak():
    r=result("Complete the sentence: Mai drives ___ than I do.","TUTOR_CONVERSATION","local_tutor_conversation",coverage={"tutor_mode":"coach","textbook_evidence":False,"tutor_language":"en"})
    displayed,spoken,t=verified(r)
    assert "___" in displayed and "blank" in spoken and "___" not in spoken
    assert "more carefully" not in spoken and t["language"]=="en"
    assert _speech_proof(spoken,t)


def test_social_mode_structured_quiz_blank_is_projected_naturally():
    r=result("Complete the sentence: Mai drives ___ than I do.","TUTOR_CONVERSATION","local_tutor_conversation",coverage={"tutor_mode":"social","textbook_evidence":False,"tutor_language":"en"})
    r["ollama_telemetry"]={"activity":"quiz","status":"practice_question"}
    displayed,spoken,t=verified(r)
    assert "___" in displayed and "blank" in spoken and "___" not in spoken
    assert "more carefully" not in spoken and _speech_proof(spoken,t)
