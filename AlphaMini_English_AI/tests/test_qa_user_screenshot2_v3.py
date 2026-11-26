"""Natural-language QA regression for screenshot #2 and paraphrases.

Uses the actual saved Grade 4 Volume 1 Dataset page rather than fabricating
an ex:Exercise assertion. No writes to source data or production Fuseki.
"""
from __future__ import annotations

import json
from pathlib import Path

from src.ingestion.grade_collections import build_collections
from src.question_answering.lexical_intent_v3 import parse_lexical_question
from src.question_answering.intent_classifier import classify_intent
from src.question_answering.source_exercise_v3 import _activity_candidates
from src.web.routes_chat import _build_evidence


def test_word_occurrence_paraphrases_and_bilingual_scope():
    prompts = [
        'Từ "book" xuất hiện ở những trang nào trong các sách Global Success lớp 1 đến lớp 5?',
        "Ở những trang nào có từ book trong sách Global Success lớp 3 tập 1?",
        "What pages does the word book appear on in grade 3 volume 2?",
        "Liệt kê các trang mà từ apple xuất hiện.",
        "How many occurrences of the word school appear in the books?",
    ]
    for question in prompts:
        parsed = parse_lexical_question(question)
        assert parsed, question
        assert parsed.intent == "FIND_WORD_OCCURRENCES", question
        assert classify_intent(question).intent == parsed.intent


def test_word_sense_still_remains_distinct_from_occurrence_lookup():
    prompt = ('Tất cả những lần xuất hiện của từ "book" trong bộ sách '
              'có cùng một nghĩa không? Hãy dẫn chứng theo ngữ cảnh.')
    lexical = parse_lexical_question(prompt)
    assert lexical and lexical.intent == "COMPARE_WORD_SENSE"
    assert classify_intent(prompt).intent == "COMPARE_WORD_SENSE"
    # The new glossary QA branch now supports ordinary word meanings;
    # unlike a Word Sense comparison, it only returns source glossary rows.
    assert parse_lexical_question("Từ book nghĩa là gì?").intent == "GET_WORD_MEANING"


def test_grade4_page20_exercises_are_source_instructions_not_typed_exercise():
    catalog = build_collections()
    grade4 = next(g for g in catalog["collections"] if g["grade"] == 4)
    source = next(b for b in grade4["children"] if b["volume"] == 1)
    pdf = Path("data/datasets") / source["dataset_id"] / "dataset.json"
    dataset = json.loads(pdf.read_text(encoding="utf-8"))
    page = next(p for p in dataset["pages"] if p["page_number"] == 20)
    assert len(page["blocks"]) == 34
    # The original unanswered query mistakenly required ex:Exercise.
    assert not any(b["content_type"] == "exercise" for b in page["blocks"])
    rows = [{
        "g": "urn:test:grade4-volume1",
        "blockId": b["block_id"],
        "label": b["normalized_text"],
        "sourceKind": b["content_type"],
        "pageNum": "20",
        "pdf": dataset["source_filename"],
    } for b in page["blocks"]]
    activities = _activity_candidates(rows)
    assert len(activities) == 3, activities
    assert [x["activity"] for x in activities] == ["1", "2", "3"]
    assert activities[0]["label"] == "Look, listen and repeat."
    assert "Listen, point and say." in activities[1]["label"]
    assert activities[2]["label"] == "Let's talk."
    assert all(x["block"] for x in activities)


def test_web_evidence_renders_labels_and_block_ids_for_v3_rows():
    rows = [{
        "kind": "Instruction",
        "label": "Look, listen and repeat.",
        "block": "source-p0020-b0003",
        "pdf": "GlobalSuccess4.pdf",
    }, {
        "form": "book",
        "text": "I have a book.",
        "source_block_id": "source-p0030-b0013",
        "grade": "3",
        "volume": "1",
    }]
    evidence = _build_evidence("GET_EXERCISE", rows)
    assert evidence[0]["subject"] == "source-p0020-b0003"
    assert evidence[0]["object"] == "Look, listen and repeat."
    assert evidence[1]["subject"] == "source-p0030-b0013"
    assert evidence[1]["object"] == "I have a book."
