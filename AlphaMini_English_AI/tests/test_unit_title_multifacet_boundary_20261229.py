"""Title-only path must never swallow a second requested facet."""
from pathlib import Path
import json
import pytest
from src.question_answering.source_unit_title_focus_v1 import is_title_only
@pytest.mark.parametrize("q",[
    "Name Unit 2 and give one sourced English sentence from it in Grade 5 Volume 1.",
    "Nêu tên Unit 3 và một câu tiếng Anh có nguồn của Unit đó (lớp 4, tập 1).",
    "Tell me the title of Unit 6 and give one example.",
    "What is the title of Unit 1, and when does it start?",
    "Cho tên Unit 8, thêm một câu có nguồn trong bài.",
    "Tell me the title of Unit 3 then explain its topic.",
    "Name Unit 1 in Grade 4 and Volume 1 and when does it begin?",
])
def test_multifacet_requests_keep_all_intents(q):
    assert not is_title_only(q)
@pytest.mark.parametrize("q",[
    "What is the title of Unit 1?",
    "Tên Unit 4 là gì?",
    "Name Unit 2 in Grade 4 and Volume 1.",
    "Tên Unit 1 lớp 4 và tập 1",
])
def test_title_only_with_source_qualifier(q):
    assert is_title_only(q)
def test_all_frozen_multifacet_cq10_bypass_title_only_route():
    p=Path(__file__).resolve().parents[1]/"data/qa_eval/competency_gold_candidates_v1.json"
    rows=[x for x in json.loads(p.read_text("utf8"))["cases"] if x["cq_id"]=="CQ10"]
    assert len(rows)==32
    assert all(not is_title_only(x["question"]) for x in rows)
