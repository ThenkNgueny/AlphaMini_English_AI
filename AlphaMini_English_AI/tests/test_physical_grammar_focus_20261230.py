from src.question_answering.source_grammar_focus_v1 import lookup


def test_grade8_focused_comparatives_cite_actual_grammar_page():
    result = lookup("Explain comparative adverbs", grade=8, unit=2)
    assert result
    assert any(str(r["page"]) == "22" and r["label"].strip() == "Comparative adverbs" for r in result["proofs"])


def test_grade6_focused_compound_cite_continuation():
    result = lookup("Explain compound sentences", grade=6, unit=7)
    assert result
    assert any(str(r["page"]) == "12" and r["label"].strip() == "Conjunctions in compound sentences" for r in result["proofs"])


def test_focused_ai_stored_application_and_mistake():
    result=lookup("Explain comparative adverbs",grade=8,unit=2)
    assert result and "Lỗi thường gặp" in result["answer"]
    assert "more faster" in result["answer"] and "more clearly" in result["answer"]
    assert "Ví dụ tự đặt thêm" in result["answer"]
    assert "Lỗi thường gặp" not in lookup("Explain comparative adverbs. Give three examples", grade=8,unit=2)["answer"]
