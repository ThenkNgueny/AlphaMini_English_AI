"""Evidence fusion: one KB-led answer; RAG only adds clean new textbook quotes."""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from fastapi.testclient import TestClient

from src.web import db as webdb, chat_language
from src.web.app import app
from src.web.grounded_composer import (
    _safe_textbook_line, compose_answer, compose_rag_only, select_rag_examples,
)


SHA = "0d20233d637d6d93be1103922ee5d6918746681c430af7e5f00d02d7707ab9a4"
GRAPH = "urn:alphamini:kb-v3:source:" + SHA


def _source(text: str, page: int = 22, graph: str = GRAPH):
    return {
        "source_type": "kb_canonical_source_block",
        "verification_status": "kb_canonical_text_not_teacher_approved",
        "source_sha256": SHA,
        "source_graph": graph,
        "document_id": "ds-" + SHA[:16],
        "source_block_ids": [f"d{SHA[:24]}-p{page:04d}-b0001"],
        "grade": 3, "volume": 1, "unit_number": 3,
        "pdf_page": page, "excerpt": text, "citation": "S1",
    }


def _kb_evidence(graph=GRAPH):
    return [{
        "subject": "source-block", "predicate": "unit_sentence",
        "object": "This is Mary.",
        "raw": {"graph": graph, "source_type": "verified_source_block"},
    }]


def _fake_kb(intent="GET_UNIT_INFO", answer=None):
    return SimpleNamespace(
        answer_text=answer or (
            "**Unit 3 – Our friends** (Lớp 3, tập 1)\n"
            "**Chủ đề:** Bạn bè.\n"
            "**Mẫu câu trong Unit:**\n"
            "- I'm fine, thank you.\n"
            "**Kỹ năng thực hành:** nghe, nói.\n"
            "*Nguồn: trang PDF 22–27.*"
        ),
        intent=SimpleNamespace(intent=intent), error=None,
    )


def _fake_rag(sources=None):
    return SimpleNamespace(
        status="answered", intent="curriculum",
        sources=sources or [
            _source("LESSON 1\nThis is Mary.\nThat'sMr Long.\nHi, Mary.\nListen and say.\n", 22),
            _source("LESSON 3\nThat's Lucy.\nI'm fine, thank you.\nListen and repeat.\n", 26),
        ],
        answer="Dữ liệu KB lớp 3, tập 1, Unit 3 — Our friends:",
        retrieval_trace={},
    )


def test_one_fused_answer_inserts_rag_examples_next_to_kb_sentence_section():
    answer, trace = compose_answer(
        question="Unit 3 lớp 3 học về gì?",
        kb=_fake_kb(), rag=_fake_rag(), kb_evidence=_kb_evidence(),
    )
    assert answer.count("**Unit 3 – Our friends**") == 1
    assert "This is Mary." in answer and "That's Lucy." in answer
    assert "*(trang PDF 22)*" in answer and "*(trang PDF 26)*" in answer
    assert answer.index("**Mẫu câu trong Unit:**") < answer.index("This is Mary.")
    assert answer.index("That's Lucy.") < answer.index("**Kỹ năng thực hành:**")
    assert "I'm fine, thank you." in answer
    assert "That'sMr" not in answer
    assert "Listen and" not in answer
    assert "**KB —" not in answer and "**RAG —" not in answer
    assert "Bạn có thể đọc phần trả lời trước" not in answer
    assert trace["status"] == "added" and len(trace["additions"]) == 2
    assert all(e["source_block_ids"] and e["source_graph"] == GRAPH
               for e in trace["additions"])


def test_incorrect_sha_scope_never_augments_kb_answer():
    kb = _fake_kb()
    wrong_graph = "urn:alphamini:kb-v3:source:" + "f" * 64
    rag = _fake_rag([_source("This is Mary.", graph=wrong_graph)])
    text, trace = compose_answer(
        question="Unit 3 lớp 3", kb=kb, rag=rag,
        kb_evidence=_kb_evidence(),
    )
    assert text == kb.answer_text
    assert trace["additions"] == []


def test_rag_excerpts_cannot_forge_word_meanings_or_add_ocr_fragments():
    for text in (
        "That'sMr Long.", "Look,listen and repeat.2", "Track",
        "Listen and repeat.", "That'sLucy.", "This is Page22.",
        "Lesson 3", "Let's chant.", "a. TEST\nbad words",
        "Englishvocabularynow.", "Work in groups.",
        "The three circles of World Englishes.",
        "Make a posteraboutthis country.",
    ):
        assert _safe_textbook_line(text) is None, text
    assert _safe_textbook_line("This is Mary.") == "This is Mary."
    assert _safe_textbook_line("That's Lucy.") == "That's Lucy."
    assert _safe_textbook_line("English is one of them.") == "English is one of them."


def test_non_unit_intent_has_no_unrelated_rag_additions():
    kb = _fake_kb(intent="GET_DEFINITION")
    answer, trace = compose_answer(
        question="Nghĩa của thank là gì?",
        kb=kb, rag=_fake_rag(), kb_evidence=_kb_evidence(),
    )
    assert answer == kb.answer_text
    assert trace["status"] == "not_unit_overview"


def test_missing_kb_graph_never_promotes_rag_claims_as_verified_kb():
    kb = _fake_kb()
    answer, trace = compose_answer(
        question="Unit 3 lớp 3", kb=kb,
        rag=_fake_rag(), kb_evidence=[],
    )
    assert answer == kb.answer_text
    assert trace["status"] == "no_matching_kb_source"


def test_rag_only_does_not_dump_raw_joined_ocr():
    answer = compose_rag_only(_fake_rag())
    assert "This is Mary." in answer
    assert "That's Lucy." in answer
    assert "That'sMr Long" not in answer
    assert "LESSON 1" not in answer
    assert "trang PDF" in answer


def test_real_grade3_unit3_answer_is_single_grounded_answer(monkeypatch):
    # No Ollama external dependency: force style selection only; KB QA must
    # remain deterministic and source-backed even with Ollama enabled.
    monkeypatch.setattr(chat_language, "_ollama_style", lambda q, m: "student")
    with TemporaryDirectory(prefix="alphamini-rag-grounded-test-") as folder:
        old = webdb.DEFAULT_DB_PATH
        webdb.DEFAULT_DB_PATH = Path(folder) / "test-chat.db"
        try:
            with TestClient(app) as client:
                kb = client.post("/api/chat", json={
                    "question": "Unit 3 lớp 3 học về cái gì?",
                    "kb_enabled": True, "rag_enabled": False,
                    "ollama_enabled": False,
                })
                both = client.post("/api/chat", json={
                    "question": "Unit 3 lớp 3 học về cái gì?",
                    "kb_enabled": True, "rag_enabled": True,
                    "ollama_enabled": True,
                })
            assert kb.status_code == 200 and both.status_code == 200
            plain = kb.json()["answer_text"]
            result = both.json()
            text = result["answer_text"]
            assert "**Unit 3 – Our friends**" in text
            assert text.count("**Unit 3 – Our friends**") == 1
            assert "**RAG —" not in text and "**KB —" not in text
            assert "Bạn có thể đọc phần trả lời trước" not in text
            assert "That'sMr" not in text and "Look,listen" not in text
            assert "This is Mary." in text and "That's Lucy." in text
            assert "This is my teacher, Mr Long." in text
            assert "I'm fine, thank you." in text
            assert "Dịch:" not in text  # Ollama cannot invent wrong meanings
            assert len(result["evidence"]) > len(kb.json()["evidence"])
            assert result["rag_telemetry"]["composition"]["status"] == "added"
            assert result["ollama_telemetry"]["status"] == "applied"
        finally:
            webdb.DEFAULT_DB_PATH = old
