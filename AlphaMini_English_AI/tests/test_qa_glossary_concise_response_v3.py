"""Short glossary answers must use same-row OCR + SHA/block-checked IPA, not hardcoded words."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import json

import pytest

from src.question_answering.lexical_intent_v3 import parse_lexical_question
from src.question_answering.intent_classifier import classify_intent
from src.question_answering.service import ConversationContext
import src.question_answering.source_glossary_v3 as glossary


def _rows(term: str):
    found=[]
    from src.ingestion.grade_collections import build_collections
    for group in build_collections()["collections"]:
        for child in group["children"]:
            path=Path("data/datasets")/child["dataset_id"]/"dataset.json"
            data=json.loads(path.read_text(encoding="utf-8"))
            found.extend(glossary.glossary_rows_for_term(
                data,term,grade=group["grade"],volume=child["volume"]))
    return found


def _run(monkeypatch, question: str, *, patched_rows=None):
    lexical=parse_lexical_question(question)
    assert lexical is not None, question
    rows=_rows(lexical.term) if patched_rows is None else patched_rows
    if patched_rows is not None:
        # Ensure the patched source rows are actually used by the formatter.
        monkeypatch.setattr(glossary, "glossary_rows_for_term",
                            lambda dataset, term, *, grade, volume: [
                                r for r in patched_rows
                                if r.grade == grade and r.volume == volume
                            ])
    graphs=sorted({row.graph_uri for row in rows})
    books={g:[SimpleNamespace(grade=next(r.grade for r in rows if r.graph_uri==g),
                             volume=next(r.volume for r in rows if r.graph_uri==g))]
           for g in graphs}
    idx=SimpleNamespace(dataset_graphs=graphs,dataset_books=books)
    service=SimpleNamespace(
        _graph_index=lambda:idx,context=ConversationContext(),
        fuseki=SimpleNamespace(query=lambda query:{"results":{"bindings":[]}}),
        _bindings_to_rows=lambda raw:[],
    )
    # Formatting-only test. Separate QA staging test verifies exact RDF cells.
    monkeypatch.setattr(glossary,"_validated_rows",
                        lambda svc,candidates:(list(candidates),"SELECT verified",{"results":{"bindings":[]}}))
    result=glossary.answer_word_entry(
        service,question,term=lexical.term,intent=classify_intent(question))
    assert result.error is None
    return result


def test_book_meaning_exact_short_format(monkeypatch):
    result=_run(monkeypatch,"Từ book nghĩa là gì?")
    answer=result.answer_text
    assert answer.startswith("Từ “book” — nghĩa và cách đọc theo bảng từ vựng Global Success.")
    assert answer.count("Nghĩa tiếng Việt: quyển sách")==2
    assert "Lớp 1, tập 1, trang PDF 74 (U1)" in answer
    assert "Lớp 3, tập 1, trang PDF 78" in answer
    assert answer.index("Lớp 1, tập 1") < answer.index("Lớp 3, tập 1")
    assert "Phiên âm IPA" not in answer
    assert "Chi tiết ID block" not in answer
    assert "Đã đối chiếu hình" not in answer
    assert "Lưu ý:" not in answer
    assert "SPARQL" not in answer
    assert "cùng Word Sense" not in answer
    assert len(answer.splitlines())<=7


@pytest.mark.parametrize("question",[
    "Từ book có phát âm là gì?",
    "Từ book có phát ấm là gì?",
    "Từ book phát âm như thế nào?",
    "Cách đọc của book",
    "How do you pronounce book?",
    "Từ book có nghĩa và cách phát âm là gì?",
])
def test_book_pronunciation_is_real_checked_source_not_omitted(monkeypatch,question):
    result=_run(monkeypatch,question)
    answer=result.answer_text
    assert result.intent.intent in ("GET_WORD_PRONUNCIATION","GET_WORD_ENTRY")
    assert answer.count("Phiên âm IPA: /bʊk/")==2
    assert answer.count("Nghĩa tiếng Việt: quyển sách")==2
    assert "Truy vấn" not in answer
    assert len(answer.splitlines())<=9
    corrected=[r for r in result.rows if r["kind"]=="glossary_pronunciation_pdf_checked"]
    assert len(corrected)==2
    assert all(r["label"]=="/bʊk/" and r["block"].endswith(("b0018","b0027")) for r in corrected)


def test_unreviewed_scanned_ipa_labeled_as_ocr_not_certified(monkeypatch):
    result=_run(monkeypatch,"Từ cat phát âm như thế nào?")
    assert result.rows
    answer=result.answer_text
    assert "Phiên âm OCR (chưa đối chiếu PDF):" in answer
    assert "Phiên âm IPA:" not in answer
    assert "Đã đối chiếu hình" not in answer


def test_missing_ipa_must_not_be_invented(monkeypatch):
    base=_rows("book")
    altered=[replace(r,ipa_ocr=None,parts=tuple((k,b,v) for k,b,v in r.parts
                                                if k!="pronunciation")) for r in base]
    result=_run(monkeypatch,"Từ book phát âm như thế nào?",patched_rows=altered)
    assert "Phiên âm: chưa tìm thấy trong dữ liệu sách đã scan." in result.answer_text
    assert "Phiên âm IPA: /bʊk/" not in result.answer_text


def test_only_source_attached_grammar_structure_appears(monkeypatch):
    row=_rows("book")[0]
    plain=_run(monkeypatch,"Từ book nghĩa là gì?",patched_rows=[row])
    assert "Chú thích cấu trúc:" not in plain.answer_text
    structured=replace(row,parts=row.parts+(("grammar_structure","source-structure-block",
                                              "verb + object"),))
    result=_run(monkeypatch,"Từ book nghĩa là gì?",patched_rows=[structured])
    assert "Chú thích cấu trúc: verb + object" in result.answer_text
    assert any(r["kind"]=="glossary_grammar_structure" for r in result.rows)

