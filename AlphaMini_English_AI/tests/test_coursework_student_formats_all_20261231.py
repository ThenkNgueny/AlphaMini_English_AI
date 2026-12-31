"""Real source exercises and general formatting, not per-question canned answers."""
import json,re
from pathlib import Path
from uuid import uuid4
import pytest
from test_full_book_section_reconciliation_20261230 import client
from src.question_answering.coursework_presentation_v1 import body_lines,exercise_block
from src.question_answering.coursework_student_format_v2 import dialog_turns,complete_instruction
from src.question_answering.coursework_enrichment_v1 import enrich_task
from src.question_answering.coursework_index_v1 import book_index
from src.question_answering.coursework_answer_v1 import MISSING
from src.question_answering.coursework_machine_spacing_v1 import machine_spacing,signature
from src.question_answering.coursework_student_layout_v1 import student_layout_digest

def test_generic_forms():
    dialogue=body_lines(["Linh: | Where do you live?","An:","I live near a park","in the city.","Linh: Do you like it?","An: Yes, I do."],"Complete the conversation.",[])
    assert "**An:** I live near a park in the city." in dialogue and "**Linh:** Where do you live?" in dialogue,dialogue
    choices=body_lines(["1. Choose the correct word.","A. red | B. blue | C. green","2. Choose again.","A. one | B. two | C. three"],"Choose",[])
    assert "- A. red" in choices and "- C. three" in choices,choices
    match=body_lines(["1. cat | a. lớn","2. big | b. mèo"],"Match",[])
    assert "**Cột A**" in match and "**Cột B**" in match
    bank=body_lines(["early","fast","1. We arrived _____.","2. It moves _____."],"Complete the sentences with words from the box.",[])
    assert any(x.startswith("**Từ cho sẵn:**") for x in bank) and any("Câu 2." in x for x in bank),bank
    writing=body_lines(["Write about your holiday","and the people you met."],"Write a paragraph",[])
    assert writing==["Write about your holiday and the people you met."],writing
    # Do not fabricate missing options, speakers, or four-choice tests.
    assert not any("D." in x for x in choices)

@pytest.mark.parametrize("mode",["kb","rag","hybrid"])
@pytest.mark.parametrize("q",[
 "Cho bài tập văn bản trang PDF 118 lớp 10 tập 1 Unit 10, có đáp án",
 "Cho các bài tập Looking Back Unit 10 lớp 10 tập 1 có đáp án",
])
def test_grade10_screenshot_source(client,mode,q):
    d=client.post("/api/chat",json=dict(question=q,session_id=uuid4().hex,grade_scope=10,unit_scope=10,kb_enabled=mode!="rag",rag_enabled=mode!="kb",ollama_enabled=False)).json()
    a=d["answer_text"];assert not d.get("error") and d.get("evidence"),d
    assert "Choose the correct words to complete the conversation." in a,a
    assert "When travelling, we should not (4) litter / impact on the street." in a,a
    assert "**Mai:**" in a and "**Ms Hoa:**" in a,a
    assert "Well,theaimof" not in a and " · TRI" not in a,a
    assert "Put the verbs in brackets in the correct forms." in a and "If I (be)" in a,a
    assert "Câu 4: had; would go" in a,a
    assert "Đáp án phần có đủ căn cứ" not in a,a

def test_all_selected_text_exercise_forms():
    d=json.loads(Path("data/working/coursework_text_catalog_v1.json").read_text("utf8"))
    count=0;forms={};grades=set();warnings=[]
    for b in d["books"]:
        graph="urn:alphamini:kb-v3:source:"+b["source_sha256"]
        byid={r["block"]:r for r in book_index(graph)["items"]}
        for selected in b["items"]:
            raw=byid[selected["exercise_block"]]
            row=enrich_task(raw,readback=lambda *_:True,show_answers=True)
            text="\n".join(exercise_block(row,1,"Scope",None,MISSING,student_format=True))
            assert "PDF trang "+str(row["page"]) in text and "**Yêu cầu:**" in text,(row,text)
            assert "Lời giải biên soạn" not in text and "Căn cứ: trang PDF" not in text
            assert len(text)>45
            if row.get("student_layout_reviewed"):assert student_layout_digest(raw)
            # Audit apparent remaining line-level OCR noise rather than claim
            # the layout test is equivalent to visual transcription accuracy.
            merged=re.findall(r"\b[A-Za-z]{22,}\b",text)
            if merged:warnings.append((b["grade"],b["volume"],raw["page"],raw["block"],len(merged),merged[:2]))
            title=text.split("### Bài 1 – ",1)[1].split(" (PDF trang",1)[0]
            forms[title]=forms.get(title,0)+1;grades.add(b["grade"]);count+=1
    assert count>=468 and len(grades)==12
    print("TEXT_FORMS",count,forms,"RESIDUAL_LONG_TOKENS",len(warnings),warnings[:15],flush=True)
