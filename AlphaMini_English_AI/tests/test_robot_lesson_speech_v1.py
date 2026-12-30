"""The robot reads only brief source-derived English practice from long lessons.

No exact grade/Unit mapping; the first safe Wordlist terms and a literal
English example are selected from the original Core answer. The full answer
must remain intact on screen and in SQLite.
"""
import copy
import hashlib

import pytest
from src.robot.chat_presentation import speech_projection, display_text
from src.robot.lesson_speech import (
    select_unit_speech, MAX_UNIT_SPEECH_CHARS, MAX_UNIT_SPEECH_WORDS
)
from src.robot.education_client import speech_chunks


def _unit_fixture(*, grade=4, unit=1, wordlist=None, quotes=None):
    if wordlist is None:
        wordlist = [
            ("america", "nưc Hoa Kì"),
            ("australia", "nưc Ô-xtơ-rây-li-a"),
            ("britain", "nuóc Anh"),
            ("japan", "nước Nhật"),
            ("malaysia", "nước Ma-lay-xi-a"),
            ("singapore", "nưóc Xinh-ga-po"),
            ("thailand", "nưc Thái Lan"),
            ("viet nam", "nưc Vit Nam"),
        ]
    if quotes is None:
        quotes = [
            "Where are you from?",
            "Hello, Lucy. Where are you from?",
            "Hello, Mary. Where are you from?",
        ]
    vocab_lines = "\n".join(f"- **{word}** — {meaning}" for word, meaning in wordlist)
    quote_lines = "\n".join(f"> {sentence}" for sentence in quotes)
    answer = (
        f"**Phạm vi tra cứu:** Lớp {grade} (theo câu hỏi)\n\n"
        f"**Unit {unit} – My friends** (Bạn bè của em) — Lớp {grade}, tập 1\n\n"
        "**Unit này học về gì?** Với chủ đề Bạn bè của em, "
        "em nhận biết và gọi tên các từ america, australia.\n\n"
        "### 1. Từ vựng cần học\n\n"
        "**Từ vựng trong Wordlist của Unit:**\n"
        + vocab_lines
        + "\nNguồn: Global Success lớp 4, tập 1, trang PDF 6.\n\n"
        + "### 2. Mẫu câu và ngữ pháp thực hành\n"
        + "Sách tập trung vào nghe, đọc và nói từ/câu ngắn; "
          "chưa thấy mẫu cấu trúc đủ rõ để đưa công thức.\n\n"
        + "### 3. Một đến hai đoạn luyện đọc từ sách\n"
        + "Unit này chủ yếu có bài đọc theo nhịp, lời bài hát hoặc hội thoại ngắn.\n\n"
        + "**Đoạn 1 — Lời bài hát luyện đọc và nói (trang PDF 13)**\n"
        + quote_lines
        + "\n**Nguồn:** Global Success, Unit trang PDF 12, 13; Wordlist PDF trang 6."
    )
    return {
        "answer_text": answer,
        "intent": "GET_UNIT_INFO",
        "error": None,
        "evidence": [{"subject": "source-a", "predicate": "source_pdf"}],
    }


def test_grade4_unit1_speaks_all_source_wordlist_words_never_sample_sentence():
    original = _unit_fixture()
    untouched = copy.deepcopy(original)
    display, speech, telemetry = speech_projection(original, "lấy unit 1 lớp 4")
    assert speech == "america. australia. britain. japan. malaysia. singapore. thailand. viet nam."
    assert telemetry["method"] == "vi_source_unit_vocabulary_only"
    assert telemetry["vocabulary_spoken_count"] == 8
    assert telemetry["example_spoken_count"] == 0
    assert telemetry["screen_keeps_full_answer"] is True
    assert len(speech) <= MAX_UNIT_SPEECH_CHARS
    assert len(speech.split()) <= MAX_UNIT_SPEECH_WORDS
    assert "malaysia" in display and "Hello, Lucy" in display
    assert "nưc Hoa Kì" in display  # Original source content remains, not guessed.
    assert "###" not in speech and "PDF" not in speech
    assert "nưc" not in speech and "Unit này" not in speech
    assert original == untouched
    assert telemetry["spoken_sha256"] == hashlib.sha256(speech.encode()).hexdigest()
    assert telemetry["display_sha256"] == hashlib.sha256(display.encode()).hexdigest()


def test_all_unit_variants_apply_same_rule_without_hardcoding_grade():
    for grade, unit in [(1, 4), (5, 6), (9, 3), (12, 10)]:
        result = _unit_fixture(
            grade=grade, unit=unit,
            wordlist=[("meaningful", "chưa rõ"), ("world", "thế giới"),
                      ("environment", "môi trường"), ("friends", "bạn bè"),
                      ("culture", "văn hóa")],
            quotes=["How are you?", "Hello, my friends."]
        )
        spoken = speech_projection(result, f"lấy unit {unit} lớp {grade}")[1]
        assert "meaningful. world. environment. friends" in spoken
        assert "How are you?" not in spoken
        assert len(spoken) <= MAX_UNIT_SPEECH_CHARS


def test_missing_textbook_examples_reads_only_source_vocabulary():
    result = _unit_fixture(quotes=[])
    speech = speech_projection(result)[1]
    assert "america. australia. britain. japan." in speech
    assert "Mẫu câu" not in speech
    assert "trang PDF" not in speech


def test_missing_wordlist_with_source_quote_must_be_silent():
    result = _unit_fixture(wordlist=[])
    speech = speech_projection(result)[1]
    assert speech == ""
    assert "america" not in speech
    assert "nưc" not in speech



def test_bullet_sentence_and_generic_unit_wordlist_source_format():
    result = _unit_fixture(wordlist=[], quotes=[])
    answer = result['answer_text']
    answer = answer.replace('**Từ vựng trong Wordlist của Unit:**', '**Từ vựng trong Unit:**\n- **social media** — mạng xã hội\n- **daily routine** — sinh hoạt hằng ngày')
    answer = answer.replace('### 2. Mẫu câu và ngữ pháp thực hành', '### 2. Mẫu câu và ngữ pháp thực hành\n**Mẫu câu trong Unit:**\n- **Where do you live?**\n- We live in our city.')
    result['answer_text'] = answer
    speech = speech_projection(result)[1]
    assert 'social media. daily routine' in speech
    assert 'Where do you live?' not in speech
    assert 'mạng xã hội' not in speech
    assert len(speech) <= MAX_UNIT_SPEECH_CHARS

def test_uncited_unit_has_no_voice_extraction():
    result = _unit_fixture()
    result["evidence"] = []
    _, speech, telemetry = speech_projection(result)
    assert speech == ""
    assert telemetry["method"] == "vi_vocabulary_only_display"


def test_missing_both_sections_directs_to_visual_reading_not_generic_prose():
    result = _unit_fixture(wordlist=[], quotes=[])
    display, speech, telemetry = speech_projection(result)
    assert speech == ""
    assert "### 2." in display
    assert "Từ vựng" not in speech
    assert telemetry["speech_available"] is False
    assert telemetry["screen_only_reason"] == "unit_has_no_verified_vocabulary"


def test_sample_sentence_cannot_be_fabricated_from_unquoted_prose():
    result = _unit_fixture(wordlist=[], quotes=[])
    result["answer_text"] = result["answer_text"].replace(
        "Sách tập trung vào nghe, đọc và nói", 
        "Where are you from? Sách tập trung vào nghe, đọc và nói"
    )
    assert select_unit_speech(result).selected_examples == ()


def test_bounded_long_words_and_no_truncated_english_example():
    result = _unit_fixture(
        wordlist=[("supercalifragilistic", "kiến thức"),
                  ("extraterrestrialism", "ngoài hành tinh"),
                  ("telecommunication", "liên lạc"),
                  ("bioenvironmentalism", "môi trường"),
                  ("internationalization", "quốc tế"),
                  ("phoneticrepresentation", "phát âm")],
        quotes=["Where are you from? Please tell me about your country, your "
                "favorite person, your local school and everything in the world?"]
    )
    speech = speech_projection(result)[1]
    assert len(speech) <= MAX_UNIT_SPEECH_CHARS
    assert len(speech.split()) <= MAX_UNIT_SPEECH_WORDS
    assert "Phần còn lại" not in speech
    assert "Mẫu câu:" not in speech
    assert "Where are you from?" not in speech


def test_full_screen_answer_and_speech_replay_are_deterministic():
    result = _unit_fixture()
    original_speech = speech_projection(result, "lấy unit 1 lớp 4")
    saved = {
        "answer_text": result["answer_text"],
        "intent": result["intent"],
        "error": None,
        "evidence": result["evidence"],
    }
    replay_speech = speech_projection(saved, "lấy unit 1 lớp 4")
    assert replay_speech == original_speech
    assert " ".join(speech_chunks(original_speech[1], limit=48)) == original_speech[1]


def test_other_intents_still_allow_direct_glossary_and_short_vocabulary():
    result = {
        "intent": "GET_WORD_MEANING",
        "answer_text": "**Từ “book”**\n**Nghĩa tiếng Việt:** quyển sách\nNguồn: sách.",
        "evidence": [{"subject": "block"}],
    }
    assert speech_projection(result)[1] == "book."


@pytest.mark.parametrize("unsafe_quote", [
    "> SourceBlock from PDF 13!",
    "> https://example.com/answer.",
    "> <script>alert(1)</script>",
    "> Where are you from? # Unit 4",
])
def test_unsafe_non_sentence_quote_not_spoken(unsafe_quote):
    result = _unit_fixture(wordlist=[], quotes=[])
    result["answer_text"] = result["answer_text"].replace(
        "**Nguồn:** Global Success", unsafe_quote + "\n**Nguồn:** Global Success"
    )
    assert "Mẫu câu:" not in speech_projection(result)[1]
