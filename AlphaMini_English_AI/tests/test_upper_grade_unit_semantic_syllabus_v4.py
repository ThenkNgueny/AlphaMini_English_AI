"""Regression: upper-grade teaching summary cites printed Unit syllabus.

Grade 1-5 retains sentence-pattern inference. Grade 6-12 does not misstate a
random example question as the central topic of Family Life.
"""
from src.question_answering.unit_understanding_v1 import (
    build_unit_profile,render_unit_profile,
)


def test_grade10_unit_family_life_uses_printed_syllabus_not_random_question():
    sha="a"*64
    graph="urn:alphamini:kb-v3:source:"+sha
    header_id=f"d{sha[:24]}-p0008-b0001"
    chosen={
        "grade":10,"volume":1,"number":1,"title":"Family life",
        "graph":graph,"first":8,"stop":18,"header_block":header_id,
    }
    source_blocks=[
        ("Family life","heading"),("This unit includes:","other"),
        ("LANGUAGE","heading"),("Pronunciation","heading"),
        ("Vocabulary","heading"),("Grammar","heading"),("SKILLS","heading"),
        ("Reading: Reading for specific information","other"),
        ("Speaking: Explaining why children should do housework","other"),
        ("Listening: Listening for specific information","other"),
        ("Writing: Writing about family routines","other"),
        ("Do you have similar family routines?","example_sentence"),
    ]
    rows=[
        {
            "grade":"10","volume":"1","graph":graph,
            "page":"8", "block":f"d{sha[:24]}-p0008-b{i:04d}",
            "label":text,"kind":kind,
        }
        for i,(text,kind) in enumerate(source_blocks,1)
    ]
    profile=build_unit_profile(chosen,rows)
    outline=profile["printed_learning_outline"]
    assert outline["status"]=="verified_printed_unit_syllabus"
    assert {f["label_vi"] for f in outline["fields"]}>={
        "kiến thức ngôn ngữ","từ vựng","ngữ pháp","đọc","viết",
    }
    assert not profile["learning_objectives"]
    context=profile["main_context"]
    assert context["status"]=="verified_printed_unit_syllabus"
    assert "Family" in context["summary_vi"] or "gia đình" in context["summary_vi"].lower()
    assert "hỏi người khác có đồ vật" not in context["summary_vi"]
    answer, evidence=render_unit_profile(profile)
    assert "Unit 1 – Family life" in answer
    assert "Các mục học được in trực tiếp" in answer
    assert evidence
    assert all(r["graph"]==graph and r["block"].startswith("d") for r in evidence)
