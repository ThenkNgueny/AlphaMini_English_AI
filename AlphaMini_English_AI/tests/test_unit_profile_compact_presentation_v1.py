"""Learner-facing Unit descriptions are concise; RDF evidence stays in rows."""
from __future__ import annotations

from src.question_answering.unit_understanding_v1 import (
    render_unit_profile_compact, _clean_teaching_word,
)
from tests.test_unit_understanding_v1 import _chosen, _rows
from src.question_answering.unit_understanding_v1 import build_unit_profile


def test_compact_answer_has_one_source_footer_and_keeps_provenance_rows():
    profile = build_unit_profile(_chosen(), _rows())
    profile["main_context"] = {
        "topic_vi": "Lớp học",
        "summary_vi": "Trong mục giới thiệu bài học của sách, các phần được ghi nhận gồm: từ vựng, kỹ năng.",
        "status": "source_heading_only",
    }
    profile["vocabulary"] += [
        {"word": "forshopping", "evidence": [{"page": 21, "block": "dummy", "graph": "dummy"}]},
        {"word": "bag for her", "evidence": [{"page": 21, "block": "dummy", "graph": "dummy"}]},
    ]
    rendered, evidence = render_unit_profile_compact(profile)
    assert "Unit 7" in rendered
    assert "**Chủ đề:** Lớp học" in rendered
    assert "forshopping" not in rendered
    assert "bag for her" not in rendered
    assert rendered.count("Nguồn: trang PDF") == 1
    assert rendered.rstrip().endswith(".*")
    assert "(Chứng cứ:" not in rendered
    assert "Mức kiểm chứng" not in rendered
    assert "chưa có diễn giải tiếng Việt" not in rendered
    assert "chưa có bản dịch" not in rendered
    assert "SourceBlock" not in rendered
    assert evidence and evidence[0]["block"] and evidence[0]["graph"]


def test_compact_only_uses_observed_terms_no_invented_topics():
    profile = build_unit_profile(_chosen(), _rows())
    profile["main_context"] = {"status": "source_heading_only", "topic_vi": None}
    profile["vocabulary"] = [{
        "word": "Recycle", "evidence": [{"page": 23, "block": "d123", "graph": "urn:a"}],
    }]
    profile["learning_activities"] = []
    text, rows = render_unit_profile_compact(profile)
    # An unmatched external vocabulary block cannot be labeled as the
    # Unit's term; verified title/Unit source words may still be shown.
    assert "**Recycle**" not in text
    assert "bảo vệ môi trường" not in text
    assert text.count("trang PDF") == 1
    assert not any("trang" in line for line in text.splitlines() if "Nguồn:" not in line)


def test_rejects_suspect_or_clipped_vocab_without_correcting_source():
    for word in ("forshopping", "use lessof", "bag for her", "ECO", "", "something"):
        assert _clean_teaching_word(word) is None, word
    assert _clean_teaching_word("plastic bottle") == "plastic bottle"
    assert _clean_teaching_word("Recycle") == "Recycle"
