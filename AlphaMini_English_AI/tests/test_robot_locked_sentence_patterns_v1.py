from types import SimpleNamespace

import pytest

from src.web.chat_locked_sentence_patterns import locked_sentence_patterns, pattern_count


@pytest.mark.parametrize("text,count",[
    ("Cho em mẫu câu Unit 1 lớp 4",5),
    ("Liệt kê 2 câu mẫu trong Unit 2 lớp 1",2),
    ("Show me 3 sentence patterns in Unit4 Grade6",3),
    ("Mẫu câu nào?",5),
    ("Viết giúp em 3 mẫu câu Unit 1 lớp 4",None),
    ("Dịch câu mẫu của Unit 1",None),
    ("Từ vựng và mẫu câu Unit 1 lớp 4",None),
    ("Từ live đọc thế nào trong Unit 11 lớp 4?",None),
])
def test_compiled_pattern_list_intent_is_strict(text,count):
    assert pattern_count(text)==count


def page(n, rows):
    return {"page_number":n,"blocks":[
        {"block_id":f"dataset00000-p{n:04d}-b{i:04d}",
         "normalized_text":text,"content_type":kind}
        for i,(text,kind) in enumerate(rows)
    ]}


class Reader:
    def registered_source(self,grade,volume):
        if volume==2:
            raise ValueError("book absent")
        return SimpleNamespace(grade=grade, volume=volume, dataset_id="unit-fixture",source_sha256="a"*64)

    def _unit_pages(self,book):
        return {12:1,14:1,17:2}

    def _dataset(self,book):
        return {"pages":[
            page(12,[("Where are you from?","sentence_pattern"),("Look at the pictures.","sentence_pattern"),
                     ("1. What are these?","sentence_pattern"),("Are you ...?","sentence_pattern")]),
            page(14,[("Where are you from?","sentence_pattern"),("Who's that?","sentence_pattern")]),
            page(17,[("What is her name?","sentence_pattern")]),
        ]}


def test_only_scoped_complete_and_unique_patterns_with_physical_evidence():
    result=locked_sentence_patterns("Cho 3 mẫu câu lớp 4 Unit 1",reader=Reader(),grade=4,unit=1)
    assert result.status=="answered" and result.intent=="GET_ENGLISH_SENTENCES"
    assert "2/3" in result.answer
    assert {s["pdf_page"] for s in result.sources}=={12,14}
    assert all(s["unit_number"]==1 and s["grade"]==4 for s in result.sources)
    assert "Look at the pictures." not in result.answer and "What is her name?" not in result.answer
    assert result.retrieval_trace["embedding_executed"] is False and not result.speech_text


def test_requested_count_graph_and_nonexistent_unit_are_enforced():
    source=Reader()
    answer=locked_sentence_patterns("Cho 1 mẫu câu",reader=source,grade=4,unit=1)
    assert len(answer.sources)==1
    wrong=locked_sentence_patterns("Cho 1 mẫu câu",reader=source,grade=4,unit=1,graph="urn:wrong")
    assert wrong.status=="insufficient_evidence" and not wrong.sources
    missing=locked_sentence_patterns("Cho 1 mẫu câu",reader=source,grade=4,unit=3)
    assert missing.status=="insufficient_evidence" and not missing.sources
