"""All registered books and review sections share clean exercise presentation."""
import json
from pathlib import Path
from uuid import uuid4
from copy import deepcopy
import re
import pytest
from test_full_book_section_reconciliation_20261230 import client
from src.question_answering.coursework_index_v1 import book_index,GRAPH
from src.question_answering.coursework_presentation_v1 import exercise_block
from src.question_answering.coursework_layout_v2 import extract_review_tasks,format_exercise
from src.question_answering.curriculum_sections_v1 import section_index
from src.question_answering.coursework_answer_v1 import MISSING
from src.question_answering.coursework_learner_notes_v1 import _REDUNDANT

CATALOG=json.loads(Path("data/working/coursework_text_catalog_v1.json").read_text("utf8"))
BOOKS=CATALOG["books"]

def no_notes(text):
    for prefix in _REDUNDANT:
        assert not any(s.strip().lstrip("*").startswith(prefix) for s in text.splitlines()),(prefix,text)
    assert "*Căn cứ: trang PDF" not in text

def test_all_book_and_review_renderers():
    count=reviews=0
    grades=set();units=set()
    for book in BOOKS:
        graph=GRAPH+book["source_sha256"];grades.add(book["grade"])
        for row in book_index(graph)["items"]:
            before=deepcopy(row)
            text="\n".join(exercise_block(row,1,"Scope",None,MISSING))
            assert row==before
            assert re.search(r"^### Bài 1 .*\(PDF trang "+str(row["page"])+r"(?:[,)]|$)",text,re.M),text
            no_notes(text);count+=1
            if row.get("unit") is not None:units.add((row["grade"],row["volume"],row["unit"]))
        regions=[r for r in section_index(graph)["regions"] if r["kind"] in {"review","selfcheck","looking_back","funtime","extensionactivities"}]
        for row in extract_review_tasks(regions):
            text=format_exercise(row,1)
            assert "(PDF trang "+str(row["page"]) in text,text
            no_notes(text);reviews+=1
    assert count>=4000 and reviews>200 and len(grades)==12 and len(BOOKS)==16
    print("OFFLINE_RENDER_COUNT",count,"REVIEW_TASKS",reviews,"UNITS",len(units),"GRADES",len(grades),flush=True)

@pytest.mark.parametrize("book",BOOKS,ids=[f"g{b['grade']}v{b['volume']}" for b in BOOKS])
@pytest.mark.parametrize("mode",["kb","rag","hybrid"])
def test_every_book_text_exercise(client,book,mode):
    row=next((x for x in book["items"] if x.get("answer_items")),book["items"][0])
    grade,vol,page=book["grade"],book["volume"],row["page"]
    q=f"Cho bài tập văn bản trang PDF {page} lớp {grade} tập {vol} có đáp án, không lấy bài nghe."
    result=client.post("/api/chat",json=dict(question=q,session_id=uuid4().hex,grade_scope=grade,kb_enabled=mode!="rag",rag_enabled=mode!="kb",ollama_enabled=False)).json()
    assert not result.get("error") and result.get("evidence"),(grade,vol,mode,result)
    a=result["answer_text"]
    assert "PDF trang "+str(page) in a and "### Bài" in a,(grade,vol,mode,a)
    no_notes(a)
    for r in result.get("rows",[]):assert r["grade"]==grade and r["volume"]==vol
