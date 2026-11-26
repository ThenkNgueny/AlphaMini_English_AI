"""Exact physical PDF QA regression: scope, provenance, and honest abstention."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.question_answering import source_explicit_pdf_qa_v3 as mod


@pytest.mark.parametrize("query,kind,grade,volume", [
    ("Cho một câu ví dụ ở Unit 1 lớp 3 tập 1.", "unit_example", 3, 1),
    ("Give one English example sentence from Unit 1 Grade 12 Volume 1.",
     "unit_example", 12, 1),
    ("Trang PDF 99999 của sách lớp 2 tập 1 có gì?", "page", 2, 1),
    ("What is on PDF page 99999 of Grade 10 Volume 1?", "page", 10, 1),
    ("Nội dung ở trang PDF 12 sách lớp 4 tập 1?", "page", 4, 1),
])
def test_parse_explicit_pdf_scope(query, kind, grade, volume):
    result = mod.parse_exact_pdf_request(query)
    assert result is not None
    assert (result.kind, result.grade, result.volume) == (kind, grade, volume)


@pytest.mark.parametrize("query", [
    "Cho một câu ví dụ ở Unit 1 lớp 3.",  # volume not supplied
    "Give 10 sentences from Unit 1 Grade 3 Volume 1.",  # separate batch
    "How many Units are in Grade 4?",
    "What is the meaning of 'school' in Grade 5?",
    "Compare football between Grades 1 and 3.",
])
def test_narrow_parser_does_not_hijack_other_qa_routes(query):
    assert mod.parse_exact_pdf_request(query) is None


class FakeQA:
    context = None

    def __init__(self, label):
        self.label = label
        self.requests = []

        class Fuseki:
            pass

        self.fuseki = Fuseki()
        self.fuseki.query = self.query

    def query(self, query):
        self.requests.append(query)
        return {"results": {"bindings": [
            {"label": {"type": "literal", "value": self.label}}
        ]}}


def test_example_requires_exact_profile_and_live_rdf(monkeypatch, tmp_path):
    sha = "a" * 64
    graph = "urn:alphamini:kb-v3:source:" + sha
    src = {"source_sha256": sha, "source_filename": "verified.pdf",
           "pdf_total_pages": 90}
    monkeypatch.setattr(mod, "_scope_source", lambda *_: (src, graph))
    monkeypatch.setattr(mod, "_ROOT", tmp_path)
    unit_dir = (tmp_path / "data/working/unit_profiles_v1" / sha)
    unit_dir.mkdir(parents=True)
    (unit_dir / "unit-01.json").write_text(json.dumps({
        "source_graph": graph, "grade": 3, "volume": 1, "unit": 1,
        "title": "Greetings",
        "language_examples": [{
            "text": "How are you, Mai?",
            "evidence": [{"graph": graph, "page": 13,
                          "block": "daaaaa-p0013-b0012"}],
        }],
    }), encoding="utf8")
    qa = FakeQA("Hello! How are you, Mai? I'm fine.")
    req = mod.ExactRequest("unit_example", 3, 1, unit=1)
    result = mod.answer_exact_pdf_request(
        qa, "Cho một câu ví dụ ở Unit 1 lớp 3 tập 1.", req)
    assert result.error is None
    assert result.intent.intent == "GET_ENGLISH_SENTENCES"
    assert result.rows[0]["block"] == "daaaaa-p0013-b0012"
    assert result.rows[0]["page"] == "13"
    assert result.rows[0]["graph"] == graph
    assert "How are you, Mai?" in result.answer_text
    assert "verified.pdf" in result.answer_text
    assert qa.requests and "ex:sourceBlockId" in qa.requests[0]

    # RDF disagrees with the Unit profile: NEVER cite a fabricated sentence.
    qa.label = "This is a completely unrelated RDF SourceBlock."
    invalid = mod.answer_exact_pdf_request(
        qa, "Give one English example sentence from Unit 1 Grade 3 Volume 1.",
        req,
    )
    assert invalid.error == "verified_unit_examples_missing"
    assert not invalid.rows


def test_missing_page_is_not_confused_with_missing_book(monkeypatch):
    sha = "b" * 64
    src = {"source_sha256": sha, "source_filename": "grade8.pdf",
           "pdf_total_pages": 141}
    graph = "urn:alphamini:kb-v3:source:" + sha
    monkeypatch.setattr(mod, "_scope_source", lambda *_: (src, graph))
    qa = FakeQA("")
    query = "What is on PDF page 99999 of Grade 8 Volume 1?"
    result = mod.answer_exact_pdf_request(
        qa, query, mod.parse_exact_pdf_request(query))
    assert result.error is None and not result.rows
    assert "99999" in result.answer_text
    assert "141" in result.answer_text
    assert "không tồn tại" in result.answer_text
    assert "Sách vẫn có dữ liệu" in result.answer_text
    assert qa.requests == []
    assert mod.answer_exact_pdf_request(
        qa, query, mod.ExactRequest("page", 8, 1, page=15)) is None


def test_fail_closed_when_source_not_published(monkeypatch):
    monkeypatch.setattr(mod, "_scope_source", lambda *_: None)
    qa = FakeQA("ignore")
    query = "What is on PDF page 99999 of Grade 8 Volume 1?"
    result = mod.answer_exact_pdf_request(
        qa, query, mod.parse_exact_pdf_request(query))
    assert result.error == "unverified_book_scope"
    assert not result.rows
    assert qa.requests == []
