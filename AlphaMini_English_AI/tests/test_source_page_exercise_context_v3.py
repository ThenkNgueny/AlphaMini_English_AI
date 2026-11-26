"""Source-page exercises include adjacent text but not unverified answers."""
from src.question_answering.source_exercise_v3 import _activity_candidates, _SOURCE_TASK_PROMPT


def test_headings_and_ocr_other_instruction_are_recognized():
    records = [
        {"g":"urn:book","blockId":"b0001","label":"Listen and tick.","sourceKind":"heading","pageNum":"40"},
        {"g":"urn:book","blockId":"b0002","label":"1.","sourceKind":"exercise","pageNum":"40"},
        {"g":"urn:book","blockId":"b0003","label":"a","sourceKind":"other","pageNum":"40"},
        {"g":"urn:book","blockId":"b0004","label":"b","sourceKind":"other","pageNum":"40"},
        {"g":"urn:book","blockId":"b0005","label":"Read and match.","sourceKind":"other","pageNum":"40"},
        {"g":"urn:book","blockId":"b0006","label":"1. What's this?","sourceKind":"sentence_pattern","pageNum":"40"},
        {"g":"urn:book","blockId":"b0007","label":"a. It's a hand.","sourceKind":"example_sentence","pageNum":"40"},
    ]
    candidates = _activity_candidates(records)
    labels=[row["label"] for row in candidates]
    assert "Listen and tick." in labels and "Read and match." in labels
    assert any(x["text"]=="1. What's this?" for x in
               next(c for c in candidates if c["label"]=="Read and match.")["context"])
    assert not any("answer" in c and c["answer"] for c in candidates)
    assert _SOURCE_TASK_PROMPT.match("Read and complete.")


def test_numbered_answers_without_instructions_not_automatically_solved():
    rows = [
        {"g":"urn:x","blockId":"b0001","label":"1.","sourceKind":"exercise","pageNum":"15"},
        {"g":"urn:x","blockId":"b0002","label":"a","sourceKind":"other","pageNum":"15"},
        {"g":"urn:x","blockId":"b0003","label":"b","sourceKind":"other","pageNum":"15"},
    ]
    candidate=_activity_candidates(rows)
    # "1." alone is not a task to be auto solved.
    assert not candidate
