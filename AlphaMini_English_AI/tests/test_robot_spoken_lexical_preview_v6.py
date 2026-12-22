"""Tests for the browser speech adapter, never the type-in parser."""
import pytest
from src.robot.asr_lexical_preview_v6 import infer_spoken_lexical_draft,render_lexical_question

@pytest.mark.parametrize("spoken,clean",[
 ("Tự Orange Đọc thế nào à?","Từ orange đọc thế nào?"),
 ("Từ... Umbrella Đọc trí nào à?","Từ umbrella đọc thế nào?"),
 ("Tự. Mountain. Độc thế nào à?","Từ mountain đọc thế nào?"),
 ("tưởng, teacher. Đọc thế nào à?","Từ teacher đọc thế nào?"),
 ("Cũng từ. Take a photo. Đọc thế nào ạ?","Cụm từ take a photo đọc thế nào?"),
 ("cho em hỏi cụ tự Washing Machine Có nghĩa là gì?","Cụm từ washing machine có nghĩa là gì?"),
 ("Tử lemon phát âm ra sao?","Từ lemon đọc thế nào?"),
 ("Cụm từ... put on đọc thế nào?","Cụm từ put on đọc thế nào?"),
])
def test_only_the_cue_changes_when_english_head_is_observed(spoken,clean):
    r=infer_spoken_lexical_draft(spoken)
    assert r["retry_available"] and r["suggested_text"]==clean

@pytest.mark.parametrize("spoken",[
 "Độc thế nào ạ?","Cho em hỏi cũng từ. Có nghĩa là gì?",
 "Cuộc tư Watching Machine Đọc thế nào ạ?","Từ weather, kitchen đọc thế nào?",
 "Từ cái cốc có nghĩa là gì?","Cũ cử Ice cream Đọc chế nào ạ?",
])
def test_unresolved_and_ambiguous_frames_offer_retry_without_fabrication(spoken):
    r=infer_spoken_lexical_draft(spoken)
    assert r["retry_available"] and "suggested_text" not in r

@pytest.mark.parametrize("spoken",[
 "Em muốn học tiếng Anh lớp 4.","What does notebook mean?",
 "Câu ghép là gì?","Từ nay mình học Unit 5.","Hôm nay trời có nhiều mây.",
])
def test_unrelated_and_pure_english_are_unchanged(spoken):
    assert infer_spoken_lexical_draft(spoken)=={}

def test_ordinary_valid_lexical_question_stays_original():
    d=infer_spoken_lexical_draft("Từ book có nghĩa là gì?")
    assert d["retry_available"] and "suggested_text" not in d
    assert not render_lexical_question("tiếng anh","meaning")
    assert not render_lexical_question("","meaning")
    assert not render_lexical_question("kitten","other")

def test_rebuilding_asks_to_preserve_any_explicit_scope():
    r=infer_spoken_lexical_draft("Trong Unit 9 lớp 6 Tự apple đọc thế nào ạ?")
    assert r["preserve_scope"] and "suggested_text" not in r

def test_acoustic_cross_check_certifies_the_observed_headword_not_a_guessed_word():
    raw="Cuộc tư, washing machine. Đọc thế nào ạ?"
    assert "suggested_text" not in infer_spoken_lexical_draft(raw)
    x=infer_spoken_lexical_draft(raw,"corroborated_acoustic_views")
    assert x["suggested_text"]=="Cụm từ washing machine đọc thế nào?"

def test_raw_exact_text_parser_is_used_to_detect_a_malformed_already_anchored_frame():
    v=infer_spoken_lexical_draft("Cho em hỏi từ Library. Độc thế nào ạ?")
    assert v["suggested_text"]=="Từ library đọc thế nào?"
