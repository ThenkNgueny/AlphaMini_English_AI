"""Regression: review exercises are grouped by source-verified PDF layout.

Never promote OCR table row adjacency into a solution; validate actual
SourceBlock IDs and exact raw text for every reconstructed item.
"""
from __future__ import annotations

import copy
from collections import Counter

import pytest

from src.rag.kb_adapter import KBDataReader, validate_rag_citations
from src.question_answering.curriculum_answer_v1 import answer_section_rag
from src.question_answering.curriculum_sections_v1 import (
    parse_section,section_index,
)
from src.question_answering.coursework_layout_v2 import (
    reconstruct_page,extract_review_tasks,format_exercise,
)


@pytest.fixture(scope="module")
def reader():
    return KBDataReader()


def _unit8(reader):
    book=reader.registered_source(7,1)
    graph="urn:alphamini:kb-v3:source:"+book.source_sha256
    page=next(p for p in reader._dataset(book)["pages"]
              if p["page_number"]==92)
    return graph,page


def test_looking_back_is_four_actual_printed_tasks_not_ocr_fragments(reader):
    graph,page=_unit8(reader)
    tasks=reconstruct_page(page,graph=graph,grade=7,volume=1,unit=8)
    assert len(tasks)==4
    assert [(t["action"],t["layout_kind"]) for t in tasks]==[
        ("match","matching"),("give","examples"),
        ("choose","choice"),("match","matching"),
    ]
    assert [t["number"] for t in tasks]==[1,2,3,4]
    body="\n\n".join(format_exercise(t,n) for n,t in enumerate(tasks,1))
    assert body.count("### Bài ")==4
    assert "### Bài 1 – Nối" in body
    assert "### Bài 2 – Cho ví dụ" in body
    assert "### Bài 3 – Chọn đáp án" in body
    assert "### Bài 4 – Nối" in body
    assert "Dấu ·" not in body
    assert "Matchthetypes" not in body
    assert "number of people going\n\n**Nội dung bài tập**" not in body
    assert not any(t["answer_key_verified"] for t in tasks)


def test_matching_columns_are_independent_and_complete(reader):
    graph,page=_unit8(reader)
    tasks=reconstruct_page(page,graph=graph,grade=7,volume=1,unit=8)
    first=tasks[0]["structured_lines"]
    fourth=tasks[3]["structured_lines"]
    assert sum(x.startswith("- ") for x in first)==10
    assert sum(x.startswith("- ") for x in fourth)==10
    assert "- 1. science fiction film" in first
    assert "- 2. comedy" in first
    assert "- 5. fantasy" in first
    assert "- a. This type of film makes you laugh." in first
    assert "- e. This is a frightening type of film." in first
    assert "- 1. Although he arrived late," in fourth
    assert "- 2. The film received good reviews." in fourth
    assert "- b. However, the number of people going to cinemas is increasing." in fourth
    assert "vị trí cùng hàng không phải đáp án" in first[-1]
    assert "vị trí cùng hàng không phải đáp án" in fourth[-1]


def test_multiple_choice_has_six_ordered_questions_and_own_choices(reader):
    graph,page=_unit8(reader)
    third=reconstruct_page(page,graph=graph,grade=7,volume=1,unit=8)[2]
    text="\n".join(third["structured_lines"])
    assert all(f"**Câu {i}.**" in text for i in range(1,7))
    assert [text.index(f"**Câu {i}.**") for i in range(1,7)]==sorted(
        text.index(f"**Câu {i}.**") for i in range(1,7))
    assert text.count("- **A.**")==6
    assert text.count("- **B.**")==6
    assert text.count("- **C.**")==6
    assert text.count("____")>=7  # six blanks plus explanation
    assert "The film was long and ____." in text
    assert "Thefilm is too ____ with a lot of" in text
    assert "A ____ story often makes us feel afraid" in text
    assert "The road signs were ____ and we soon got lost" in text
    assert "không phải đáp án" in text


def test_source_integrity_exact_pdf_sha_page_and_block(reader):
    graph,page=_unit8(reader)
    originals={b["block_id"]:b["normalized_text"] for b in page["blocks"]}
    tasks=reconstruct_page(
        page,graph=graph,grade=7,volume=1,unit=8,
        source_check=lambda g,b,t,p: (
            g==graph and p==92 and originals.get(b)==t
        ),
    )
    assert len(tasks)==4
    ids=set()
    for task in tasks:
        assert task["graph"]==graph
        assert task["page"]==92
        assert task["unit"]==8
        for block in task["instruction_blocks"]+task["content_blocks"]:
            assert originals[block["block"]]==block["text"]
            assert block["block"] not in ids
            ids.add(block["block"])
    # If a source block readback fails, that task is DROPPED; never
    # render the partially-invalid exercise as fully certified.
    corrupt=tasks[0]["instruction_blocks"][0]["block"]
    rejected=reconstruct_page(
        page,graph=graph,grade=7,volume=1,unit=8,
        source_check=lambda g,b,t,p:b!=corrupt,
    )
    assert len(rejected)==3
    assert all(corrupt not in {b["block"] for b in t["instruction_blocks"]}
               for t in rejected)


def test_translation_invariant_layout_and_no_unit_hardcoding(reader):
    graph,page=_unit8(reader)
    expected=reconstruct_page(page,graph=graph,grade=7,volume=1,unit=8)
    shifted=copy.deepcopy(page)
    for b in shifted["blocks"]:
        if b.get("bbox"):
            for x in range(0,len(b["bbox"]),2):
                b["bbox"][x]+=175
    changed=reconstruct_page(shifted,graph=graph,grade=7,volume=1,unit=8)
    assert [(t["action"],t["layout_kind"]) for t in expected]==[
        (t["action"],t["layout_kind"]) for t in changed
    ]
    assert [t["structured_lines"] for t in expected]==[
        t["structured_lines"] for t in changed
    ]


@pytest.mark.parametrize("grade,unit,required_kinds",[
    (6,1,{"matching","numbered"}),
    (7,1,{"numbered"}),
    (8,1,{"numbered"}),
    (9,1,{"choice","numbered"}),
    (10,3,{"plain","numbered"}),
])
def test_structured_exercises_generalize_across_grade_and_unit(
    reader,grade,unit,required_kinds
):
    source=reader.registered_source(grade,1)
    graph="urn:alphamini:kb-v3:source:"+source.source_sha256
    regions=[
        x for x in section_index(graph)["regions"]
        if x["kind"]=="looking_back" and x["unit"]==unit
    ]
    tasks=extract_review_tasks(regions)
    assert len(tasks)>=3,(grade,unit,[t["label"] for t in tasks])
    assert required_kinds<={t["layout_kind"] for t in tasks}
    assert [t["number"] for t in tasks]==list(range(1,len(tasks)+1))
    assert len({t["graph"] for t in tasks})==1


def test_rag_exact_citations_and_no_split_grammar(reader):
    q="Cho tôi 4 bài tập/hoạt động ở Unit 8 lớp 7 tập 1 mục Looking back"
    rag=answer_section_rag(q,parse_section(q),reader)
    assert rag.status=="answered"
    assert len(rag.sources)>50
    assert validate_rag_citations(rag.sources)
    assert {s["grade"] for s in rag.sources}=={7}
    assert {s["pdf_page"] for s in rag.sources}=={92}
    assert "Đã trích xuất 4 bài" in rag.answer
    assert rag.answer.count("### Bài ")==4
    assert "### Bài 2 – Cho ví dụ" in rag.answer
    assert "### Bài 3 – Chọn đáp án" in rag.answer
    assert "number of people going\n\n**Nội dung bài tập**" not in rag.answer


def test_question_without_source_does_not_fabricate():
    assert reconstruct_page(
        {"page_number":17,"blocks":[]},
        graph="urn:alphamini:kb-v3:source:"+"0"*64,
        grade=7,volume=1,unit=8,
    )==[]


def test_grade5_review1_covers_five_original_tasks_across_two_pages(reader):
    book=reader.registered_source(5,1)
    graph="urn:alphamini:kb-v3:source:"+book.source_sha256
    regs=[r for r in section_index(graph)["regions"] if r["kind"]=="review"]
    assert regs
    marker=regs[0]["block"]
    regs=[r for r in regs if r["block"]==marker]
    tasks=extract_review_tasks(regs)
    assert len(tasks)==5
    assert [(t["number"],t["page"],t["layout_kind"]) for t in tasks]==[
        (1,42,"audio_choice"),
        (2,42,"speaking_questions"),
        (3,43,"matching"),
        (4,43,"reading_form"),
        (5,43,"plain"),
    ]
    sound="\\n".join(tasks[0]["structured_lines"])
    assert all(f"**Câu {i}.**" in sound for i in range(1,6))
    assert sound.count("- a. ")==sound.count("- b. ")==sound.count("- c. ")==5
    assert "Cần bản ghi âm" in sound
    speech="\\n".join(tasks[1]["structured_lines"])
    qs=["What's your address?","What's your brother like?",
        "What do you do at the weekend?","What's your favourite colour?"]
    assert all(q in speech for q in qs)
    assert [speech.index(q) for q in qs]==sorted(speech.index(q) for q in qs)
    match="\\n".join(tasks[2]["structured_lines"])
    assert "- 5. What nationality is he?" in match
    assert "- d. I'm Andy. I'm in Grade 5." in match
    assert "[Không rõ ký hiệu OCR] Because l'd like to report the news." in match
    assert "e." not in match  # missing glyph is not silently invented
    reading="\\n".join(tasks[3]["structured_lines"])
    assert "My name is Henry" in reading
    for field in ("Grade: (1)","Nationality: (2)",
                  "Address: (3)","Free-time activities: (4)","Future job: (5)"):
        assert field in reading
    writing=format_exercise(tasks[4],5)
    assert "Write about you. (30 words)" in writing
    assert "- Your future job" in writing
    assert "Read and match" not in writing
