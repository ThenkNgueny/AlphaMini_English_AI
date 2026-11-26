"""Main context should appear for an explicit multi-Unit topic request,
not for a plain list of Unit names. Reject stale/mismatched derived profiles.
"""
import json

from src.question_answering.source_unit_catalogue_v3 import answer_source_unit_catalogue
from src.question_answering.intent_classifier import classify_intent
from src.question_answering.entity_linker import link_entities
from tests.test_source_unit_catalogue_v3 import (
    _service, _mock_source_sections, G_A,
)


def _monkeypatch(monkeypatch, root):
    monkeypatch.setenv("ALPHAMINI_UNIT_PROFILE_DIR", str(root))
    monkeypatch.setattr(
        "src.question_answering.source_unit_catalogue_v3._source_ranges",
        lambda _svc, graphs: {g: [] for g in graphs},
    )
    monkeypatch.setattr(
        "src.question_answering.source_unit_catalogue_v3._unit_sections",
        _mock_source_sections,
    )


def _seed(root, *, source_graph=G_A, title="Hello"):
    path = root / G_A.rsplit(":", 1)[-1] / "unit-01.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "source_graph": source_graph,
        "grade": 3, "volume": 1, "unit": 1, "title": title,
        "content_sha256": "a"*64,
        "main_context": {
            "schema": "main-context-v5",
            "status": "source_pattern_inference",
            "topic_vi": "Lời chào",
            "summary_vi": "Học sinh luyện cách chào hỏi bạn bè qua các câu nguồn.",
            "evidence": [{"graph": G_A, "block": "daaaaaaaa-p0009-b0010",
                          "page": 9}],
        },
    }, ensure_ascii=False), encoding="utf8")


def test_list_units_with_main_context(monkeypatch, tmp_path):
    _monkeypatch(monkeypatch, tmp_path)
    _seed(tmp_path)
    q = "Liệt kê tất cả các Unit lớp 3 kèm chủ đề và nội dung chính từng Unit"
    assert classify_intent(q).intent == "LIST_UNITS"
    r = answer_source_unit_catalogue(
        _service(), q, entities=link_entities(q), intent=classify_intent(q),
    )
    assert r.error is None
    assert len(r.rows) == 4
    assert sum("main_context_vi" in x for x in r.rows) == 1
    assert "Lời chào" in r.answer_text
    assert "Học sinh luyện cách chào hỏi bạn bè" in r.answer_text
    assert "chưa có hồ sơ" in r.answer_text.lower()
    assert all(row["graph"].startswith("urn:alphamini:kb-v3:source:")
               for row in r.rows)


def test_plain_list_is_not_overloaded(monkeypatch, tmp_path):
    _monkeypatch(monkeypatch, tmp_path)
    _seed(tmp_path)
    q = "Lấy cho tui tất cả unit của sách lớp 3"
    r = answer_source_unit_catalogue(
        _service(), q, entities=link_entities(q), intent=classify_intent(q),
    )
    assert r.error is None
    assert len(r.rows) == 4
    assert not any("main_context_vi" in row for row in r.rows)
    assert "Nội dung chính" not in r.answer_text


def test_mismatched_cached_title_cannot_supply_context(monkeypatch, tmp_path):
    _monkeypatch(monkeypatch, tmp_path)
    _seed(tmp_path, title="Fabricated wrong title")
    q = "Liệt kê toàn bộ Unit lớp 3 và nội dung chính từng Unit"
    r = answer_source_unit_catalogue(
        _service(), q, entities=link_entities(q), intent=classify_intent(q),
    )
    assert r.error is None
    assert not any(row.get("topic_vi") for row in r.rows)
    assert "Lời chào" not in r.answer_text
