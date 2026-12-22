import json
from types import SimpleNamespace
from src.question_answering.learner_example_dialogue_v1 import (
    answer_followup, answer_source_question, append_sense_examples,
    parse_source_question, translate_source_question,
)


def test_distinct_sense_examples_are_not_source_quotes():
    q="Cho một ví dụ tự đặt cho mỗi nghĩa và dịch hai ví dụ."
    base="Hai nghĩa đã đọc từ sách ở trang PDF 130."
    rows=[
        dict(kind="vocabulary",word="manage",meaning="cố gắng (làm được việc gì đó)",
             meaning_status="pdf_wordlist_checked_not_gold",unit_number="7",graph="g",block="b7"),
        dict(kind="vocabulary",word="manage",meaning="quản lí",
             meaning_status="pdf_wordlist_checked_not_gold",unit_number="8",graph="g",block="b8"),
    ]
    answer,memory,error=append_sense_examples(q,base,rows)
    assert not error
    assert answer.startswith(base)
    assert answer.count("trang PDF")==1
    assert "không trích từ sách" in answer and answer.count("**Dịch:**")==2
    followup=answer_followup("Ở ví dụ thứ hai, tại sao không dịch manage là “cố gắng”?",memory)
    assert "budget" in followup and "manage + danh từ" in followup
    assert "homework" not in followup
    assert answer_followup("Lớp 7 có mấy Unit?",memory) is None


def test_unverified_meanings_cannot_seed_exercises():
    base="Chưa rõ nghĩa."
    row=dict(kind="vocabulary",word="manage",meaning="quản lí",
             meaning_status="ai_draft",unit_number="7",graph="g",block="b7")
    _,memory,error=append_sense_examples("Cho ví dụ tự đặt.",base,[row])
    assert error and not memory
    assert append_sense_examples("Ghi IPA.",base,[row])==(base,None,None)


def test_source_and_translation_are_retained_by_followup(tmp_path):
    graph="urn:alphamini:kb-v3:source:mock"
    directory=tmp_path/"mock"
    directory.mkdir()
    (directory/"unit-02.json").write_text(json.dumps(dict(
        grade=8,volume=1,unit=2,source_graph=graph,
        pdf_pages=dict(start=12,exclusive_end=19,last_with_text=18),
    )),"utf8")
    source=SimpleNamespace(grade=8,volume=1,source_sha256="mock")
    class Reader:
        profiles_root=tmp_path
        def registered_source(self,g,v):
            assert (g,v)==(8,1)
            return source
        def _dataset(self,selected):
            assert selected==source
            return {"pages":[
                {"page_number":11,"blocks":[{"block_id":"outside","normalized_text":"What are they doing?"}]},
                {"page_number":14,"blocks":[{"block_id":"source","normalized_text":"Who can you see in the photos?"}]},
            ]}
    q="Trích một câu hỏi tiếng Anh hoàn chỉnh trong Unit 2 lớp 8 tập 1, dịch sang tiếng Việt và ghi trang PDF."
    req=parse_source_question(q,8,2)
    assert parse_source_question(q,8,3) is None and parse_source_question(q,9,2) is None
    answer,rows,error,memory=answer_source_question(req,Reader())
    assert not error and rows[0]["block"]=="source"
    assert "Who can you see in the photos?" in answer and "các bức ảnh?" in answer and "PDF 14" in answer
    followup=answer_followup("Giữ nguyên bản dịch đó, giải thích riêng “can” trong câu. Đừng lấy câu khác.",memory)
    assert followup.startswith(answer) and "động từ khuyết thiếu" in followup
    unknown=answer_followup("Giải thích riêng “banana” trong câu.",memory)
    assert unknown.startswith(answer) and "từ nào có trong câu" in unknown


def test_translation_unsupported_fails_closed():
    assert translate_source_question("What is your cousin's favourite hobby?") is None
