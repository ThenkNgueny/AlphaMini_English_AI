"""Regression tests for source-checked vocabulary coverage and KB/RAG fusion."""
from __future__ import annotations

from types import SimpleNamespace

from src.rag.pipeline_adapter import run_rag_from_kb
from src.question_answering.lexical_intent_v3 import parse_lexical_question
from src.web.grounded_composer import compose_answer, compose_rag_only

SHA6 = "eaaaf74bc013a0c46be4b1705b4a5c10da98447e68b639a32e1934ed12e762d3"
GRAPH6 = "urn:alphamini:kb-v3:source:" + SHA6


def _kb(text: str, intent: str = "GET_WORD_ENTRY"):
    return SimpleNamespace(
        answer_text=text, intent=SimpleNamespace(intent=intent), error=None
    )


def _rag_one():
    return run_rag_from_kb(
        "Từ go green Unit 11 lớp 6 tập 2 có nghĩa gì và phiên âm IPA?",
        grade=6, volume=2, unit_number=11, top_k=1,
    )


def test_unit_wordlist_is_not_capped_by_retrieval_top_k():
    result = run_rag_from_kb(
        "Liệt kê toàn bộ từ vựng Unit 11 lớp 6 tập 2",
        grade=6, volume=2, unit_number=11, top_k=1,
    )
    assert result.status == "answered"
    assert result.intent == "unit_vocabulary"
    assert len(result.sources) == 12  # All image-checked entries, not top_k=1.
    assert "12/18" in result.answer
    assert "6 mục cần đối chiếu thủ công" in result.answer
    assert "từ OCR chưa duyệt" in result.answer
    assert all(s["source_sha256"] == SHA6
               and s["vietnamese"] and s["lexical_verification"] == "pdf_image_checked"
               for s in result.sources)


def test_missing_ipa_is_not_invented_and_is_explicitly_marked():
    result = run_rag_from_kb(
        "Từ vựng Unit 9 lớp 9", top_k=1,
    )
    assert result.status == "answered"
    assert len(result.sources) == 18
    assert len([s for s in result.sources if s.get("ipa")]) == 11
    assert "IPA chưa đối chiếu" in result.answer
    assert "wordlist_ipa_not_fully_checked" in result.warnings


def test_unverified_ocr_meaning_and_ipa_do_not_conflict_with_checked_wordlist():
    rag = _rag_one()
    original = (
        "Từ go green — tra cứu sách Global Success.\n"
        "• Lớp 6, tập 2, trang PDF 73:\n"
        "  Nghĩa tiếng Việt: (than thien moi\n"
        "  Phiên âm OCR (chưa đối chiếu PDF): /gaugrixn/"
    )
    answer, trace = compose_answer(
        question="Từ go green Unit 11 lớp 6 tập 2 có nghĩa gì và phiên âm IPA?",
        kb=_kb(original), rag=rag, kb_evidence=[{"raw": {"graph": GRAPH6}}],
    )
    assert "Lớp 6, tập 2, trang PDF 73" in answer
    assert "/gaugrixn/" not in answer
    assert "(than thien moi" not in answer
    assert rag.sources[0]["vietnamese"] in answer
    assert rag.sources[0]["ipa"] in answer
    assert trace["status"] == "lexical_added"
    assert trace["suppressed_ocr_fields"] == 2


def test_fusion_appends_only_missing_provenance_checked_ipa():
    rag = _rag_one()
    assert rag.status == "answered" and len(rag.sources) == 1
    source = rag.sources[0]
    original = f"Từ go green có nghĩa là {source['vietnamese']}."
    answer, trace = compose_answer(
        question="Từ go green Unit 11 lớp 6 tập 2 có nghĩa gì và phiên âm IPA?",
        kb=_kb(original),
        rag=rag,
        kb_evidence=[{"raw": {"graph": GRAPH6, "source_type": "verified_source_block"}}],
    )
    assert answer.startswith(original)
    assert source["ipa"] in answer
    assert trace["status"] == "lexical_added"
    assert len(trace["additions"]) == 1
    assert trace["additions"][0]["meaning_added"] is False
    assert trace["additions"][0]["ipa_added"] is True
    assert answer.count(source["vietnamese"]) == 1
    assert "chưa nghiệm thu giáo viên" in answer


def test_fusion_does_not_repeat_already_present_meaning_and_ipa():
    rag = _rag_one()
    src = rag.sources[0]
    original = f"{src['english']} — {src['vietnamese']} — {src['ipa']}."
    text, trace = compose_answer(
        question="Từ go green Unit 11 lớp 6 tập 2 có nghĩa gì và phiên âm IPA?",
        kb=_kb(original),
        rag=rag, kb_evidence=[{"raw": {"graph": GRAPH6}}],
    )
    assert text == original
    assert trace["status"] == "lexical_already_covered"
    assert trace["additions"] == []


def test_wrong_source_graph_and_forged_ocr_lexicon_are_rejected():
    rag = _rag_one()
    q = "Từ go green Unit 11 lớp 6 tập 2 có nghĩa gì và IPA?"
    text, trace = compose_answer(
        question=q, kb=_kb("KB original"), rag=rag,
        kb_evidence=[{"raw": {"graph": "urn:alphamini:kb-v3:source:" + "f" * 64}}],
    )
    assert text == "KB original"
    assert trace["status"] == "lexical_kb_graph_mismatch"
    bogus = SimpleNamespace(
        status="answered", intent="vocabulary", warnings=[],
        sources=[{**rag.sources[0], "evidence_role": "ocr_unverified"}],
    )
    text, trace = compose_answer(
        question=q, kb=_kb("KB original"), rag=bogus, kb_evidence=[],
    )
    assert text == "KB original"
    assert trace["status"] == "lexical_provenance_invalid"


def test_rag_only_keeps_validated_meaning_and_ipa():
    rag = _rag_one()
    assert compose_rag_only(rag) == rag.answer
    assert rag.sources[0]["ipa"] in compose_rag_only(rag)


def test_unclear_lexical_scope_does_not_enrich_a_kb_reply():
    rag = _rag_one()
    text, trace = compose_answer(
        question="go green nghĩa là gì?", kb=_kb("KB original"),
        rag=rag, kb_evidence=[],
    )
    assert text == "KB original"
    assert trace["status"] == "lexical_scope_missing"


def test_kb_lexical_analyzer_preserves_multiword_headwords():
    for question in (
        "Từ go green Unit 11 lớp 6 tập 2 có nghĩa là gì và phiên âm IPA?",
        "Từ go green nghĩa là gì?",
        "Từ mother in law nghĩa là gì?",
    ):
        parsed = parse_lexical_question(question)
        assert parsed is not None
        assert parsed.term in {"go green", "mother in law"}
    assert parse_lexical_question(
        "Từ vựng Unit 11 lớp 6 tập 2 gồm những gì?"
    ) is None

