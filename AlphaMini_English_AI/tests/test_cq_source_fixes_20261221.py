"""Regression for source-anchored CQ06/CQ10 corrections without fixture hacks."""
import re
from src.question_answering.source_sentence_fallback_v3 import verified_sentence_spans
from src.question_answering.source_sentence_batch_v3 import _ANY
from src.question_answering.source_unit_multifact_v1 import _unit_title_anchors


def _row(sha, grade, volume, unit, title, toc_page):
    return {
        "graph": "urn:alphamini:kb-v3:source:" + sha,
        "grade": str(grade), "volume": str(volume),
        "unit_number": str(unit), "unit_title": title,
        "page": str(toc_page),
    }


def test_cq10_hello_uses_real_opener_not_toc():
    rows = _unit_title_anchors(_row(
        "0d20233d637d6d93be1103922ee5d6918746681c430af7e5f00d02d7707ab9a4",
        3, 1, 1, "Hello", 4))
    assert any(r["page"] == "10" and r["block"].endswith("-p0010-b0003")
               and r["label"] == "Hello" for r in rows)
    assert not any(r["page"] == "4" for r in rows)


def test_cq10_my_family_preserves_short_title_source():
    rows = _unit_title_anchors(_row(
        "8181c9225c20091dd681725f9da3779cf20ff2fa4d8e3793498b44d597973086",
        3, 2, 11, "My family", 4))
    assert any(r["page"] == "6" and r["block"].endswith("-p0006-b0003")
               and r["label"] == "My family" for r in rows)
    assert not any(r["page"] == "4" for r in rows)


def test_cq06_extracts_only_verbatim_complete_sentence():
    text = "I like listening to music every day, and Lan likes it too. I don't like exercising,"
    result = verified_sentence_spans(text, _ANY)
    assert "I like listening to music every day, and Lan likes it too." in result
    assert all(sentence in text and sentence[-1] in ".?!" for sentence in result)
    assert not any("I don't like exercising," in sentence for sentence in result)


def test_cq06_dialogue_retains_source_block_text():
    text = "Trang: Yes, I'd love to. Can I ask Mai to join us?"
    result = verified_sentence_spans(text, _ANY)
    assert "Can I ask Mai to join us?" in result
    assert all(sentence in text for sentence in result)
