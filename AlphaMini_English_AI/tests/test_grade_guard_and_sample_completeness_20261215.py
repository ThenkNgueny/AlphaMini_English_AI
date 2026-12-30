"""Grade requests must fail closed; incomplete sample words must not impersonate a full list."""
from src.question_answering.grade_guard_v1 import unsupported_explicit_grade
from src.web.routes_chat import ChatIn, api_chat
from src.robot.vocabulary_presentation import VocabularyItem, format_vocabulary_display, spoken_vocabulary


def test_invalid_explicit_grade_is_not_silently_ignored():
    for question in (
        "Lấy 10 từ vựng của lớp 13", "Tìm 5 từ lớp 99", "grade 13 vocabulary",
        "class 0", "khối 14 học gì?", "lớp 1000",
    ):
        assert unsupported_explicit_grade(question) is not None
        result = api_chat(ChatIn(question=question))
        assert result.error == "grade_out_of_scope"
        assert result.intent == "CLARIFICATION_NEEDED"
        assert result.rows == [] and result.evidence == []
        assert "lớp 1 đến lớp 12" in result.answer_text
    for valid in ("Lấy 10 từ vựng lớp 1", "Lấy 10 từ vựng lớp 12", "12 lớp Global Success", "Unit 13 lớp 5"):
        assert unsupported_explicit_grade(valid) is None


def test_sample_does_not_show_incomplete_entries_as_fully_translated():
    def item(n, word, meaning, ipa):
        return VocabularyItem(n, word, meaning, ipa, 3, 1, 5, "source_image_checked", "source_image_checked",
                              "urn:alphamini:kb-v3:source:" + "a"*64, "d" + "b"*30)
    items = [item(1,"hello","xin chào","/həˈloʊ/"), item(2,"paint",None,None),
             item(3,"grape","quả nho","/ɡreɪp/")]
    result = {"answer_text":"3 từ vựng:"}
    display = format_vocabulary_display(result, items)
    audio = spoken_vocabulary(result, items)
    assert display.startswith("2/3 từ vựng có đủ nghĩa và IPA:")
    assert "1. **hello**" in display and "2. **grape**" in display
    assert "paint" not in display
    assert "1 từ chưa đủ dữ liệu" in display
    assert audio == "hello. grape."


def test_source_ocr_not_accepted_as_verified_sample(monkeypatch):
    from src.question_answering import vocabulary_sequence_v3 as v
    from src.question_answering.source_glossary_v3 import GlossaryRow
    row = GlossaryRow(word="culture", ipa_ocr="/eav./", meaning_ocr="nen van hoa",
                      unit_text="U1", page=6, grade=7, volume=1,
                      source_sha256="a"*64, parts=(("word","d"+"b"*30,"culture"),), pdf="fixture.pdf")
    request = v.VocabRequest("sample", 1, "entry", grade=7)
    source = [("urn:alphamini:kb-v3:source:"+"a"*64, 7, 1)]
    assert v._choose_glossary_sample([row],source,request,set()) == []
    # After real source review the *same* headword is eligible. The
    # test does not certify raw OCR; the review function owns evidence.
    monkeypatch.setattr(v,"_visually_checked_overrides",lambda _: ("nền văn hóa","/ˈkʌltʃər/",{}))
    selected = v._choose_glossary_sample([row],source,request,set())
    assert len(selected)==1 and selected[0].word=="culture"
