from src.question_answering.source_grammar_focus_v1 import lookup,requested_facets,concepts
from src.web import chat_practice_state_v1 as drill
from src.robot.source_speech_v1 import grounded_parts

Q_EN="Explain the differences between comparative adjectives and comparative adverbs. Include their meanings, structures, usage rules and irregular forms. Give three pairs of English examples with Vietnamese translations, explain why each structure is used, and cite the correct textbook pages. Finally, ask me one fill-in-the-blank question without revealing the answer."
Q_VI="Phân biệt so sánh hơn của tính từ và trạng từ, nêu các dạng bất quy tắc, dịch nghĩa từng ví dụ và giải thích vì sao dùng cấu trúc đó. Cuối cùng cho em một câu điền vào chỗ trống, không đưa đáp án."

def test_composed_grammar_bilingual_source_and_cloze():
    for q in (Q_EN,Q_VI):
        assert all(requested_facets(q).values())
        result=lookup(q,grade=8,unit=2)
        answer=result["answer"]
        assert answer.count("**Dịch:**")==3 and answer.count("**Vì sao:**")==3
        assert "Bất quy tắc" in answer and "PDF trang 19" in answer
        assert "Tên chủ điểm được đối chiếu" not in answer
        ev=[{"subject":x["block"],"predicate":"original_pdf_grammar_topic","object":x["label"],"raw":x} for x in result["proofs"]]
        cloze,state=drill.compose_source_cloze(q,ev,grade=8,unit=2,graph=result["graph"],display=answer)
        assert cloze.count("___")==1 and "more clearly" not in (answer+cloze)
        assert "key_sha256" in state and "more clearly" not in str(state)
        later=drill.transition("more clearly",[{"role":"assistant","meta":{"intent":"GET_GRAMMAR_EXPLANATION",drill._STATE_KEY:state}}],grade=8,unit=2,graph=result["graph"])
        assert later[1]["status"]=="practice_correct"

def test_negated_facets_and_scope():
    assert requested_facets("Compare comparative adjectives and comparative adverbs. Do not give Vietnamese translations. Do not ask a fill-in-the-blank.")=={"translation":False,"reason":False,"irregular":False,"cloze":False}
    assert lookup(Q_EN,grade=4,unit=2) is None

def test_focus_no_verbose_boilerplate():
    result=lookup("Explain wh-questions in Grade 6 Unit 7",grade=6,unit=7)
    assert result and "Tên chủ điểm được đối chiếu" not in result["answer"]
    assert result["proofs"] and "Ví dụ tự đặt" in result["answer"]
