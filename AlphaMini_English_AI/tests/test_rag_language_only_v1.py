"""Ollama improves presentation only; canonical QA facts never come from LLM."""
from __future__ import annotations

from src.web.chat_language import language_assist


def test_ollama_only_changes_markdown_spacing_without_prefaces():
    facts = "**Unit 11 – Our greener world**\n**Chủ đề:** Môi trường. [S1]"
    modified, status = language_assist(
        facts, question="Unit 11 học gì?", source_mode="kb_rag",
        enabled=True, has_evidence=True,
        inference=lambda question, mode: "student",
    )
    assert status["status"] == "applied"
    assert status["called"] and status["used"]
    assert "Bạn có thể đọc" not in modified
    assert modified.replace("\n\n", "\n") == facts
    assert modified != facts
    assert "[S1]" in modified


def test_untrusted_rephrasing_is_rejected_without_changing_facts():
    facts = "Nguồn sách: trang PDF 52, Unit 11, Reduce - Reuse - Recycle."
    for response in (
        "Unit 11 dạy robot bay và giảm cân",
        "concise\nUnit 11 dạy về thuốc",
        "style=concise",
        "S1", "", "student [S999]",
    ):
        answer, status = language_assist(
            facts, question="Nội dung Unit 11?", source_mode="rag_only",
            enabled=True, has_evidence=True,
            inference=lambda q, mode, value=response: value,
        )
        assert answer == facts
        assert status["status"] == "rejected_invalid_language_output"
        assert status["used"] is False


def test_no_verified_evidence_or_disabled_sources_never_contact_model():
    def reject_call(*args):
        raise AssertionError("The model must not be contacted")
    for source_mode, evidence in [
        ("off", False), ("rag_only", False), ("kb_only", False),
    ]:
        text, status = language_assist(
            "Chưa có bằng chứng.", question="Hello",
            source_mode=source_mode, enabled=True,
            has_evidence=evidence, inference=reject_call,
        )
        assert text == "Chưa có bằng chứng."
        assert status["called"] is False


def test_ollama_down_keeps_exact_source_answer():
    def offline(*args):
        raise TimeoutError("Ollama unavailable")
    facts = "KB: ball là quả bóng."
    answer, status = language_assist(
        facts, question="ball nghĩa là gì?", source_mode="kb_only",
        enabled=True, has_evidence=True, inference=offline,
    )
    assert answer == facts
    assert status["status"] == "unavailable"
    assert status["used"] is False
