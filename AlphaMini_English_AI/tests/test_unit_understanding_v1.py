"""Unit Understanding Engine v1: reproducible source-only educational summaries."""
import json
import re
from pathlib import Path

import pytest

from src.question_answering.unit_understanding_v1 import (
    VERSION, build_unit_profile, persist_unit_profile, render_unit_profile,
)

GRAPH = "urn:alphamini:kb-v3:source:" + "d" * 64


def _chosen():
    return {
        "graph": GRAPH, "grade": 4, "volume": 1, "number": 7,
        "title": "Our classroom", "first": 30, "stop": 36,
        "header_block": "ddddddddd-p0030-b0001",
    }


def _row(page, n, text, kind):
    return {
        "graph": GRAPH, "block": f"ddddddddd-p{page:04d}-b{n:04d}",
        "page": str(page), "label": text, "kind": kind,
    }


def _rows():
    return [
        _row(30, 1, "LESSON 1", "heading"),
        _row(30, 2, "Do you have any books?", "dialogue"),
        _row(30, 3, "I have two books.", "example_sentence"),
        _row(30, 4, "Look, listen and repeat.", "instruction"),
        _row(31, 2, "book", "vocabulary"),
        _row(31, 3, "chair", "vocabulary"),
        _row(32, 1, "LESSON 2", "heading"),
        _row(32, 3, "How many books do you have?", "sentence_pattern"),
        _row(33, 5, "Do you have any _?", "sentence_pattern"),
        _row(33, 6, "I'd like to go... ", "sentence_pattern"),
        _row(33, 7, "Read and complete.", "instruction"),
        _row(34, 1, "LESSON 3", "heading"),
        _row(34, 4, "I have two books.", "dialogue"),
        _row(35, 8, "Let's talk.", "instruction"),
        # Out-of-bounds source must not be included in this Unit:
        _row(36, 1, "Teacher, I like football.", "dialogue"),
        {**_row(33, 9, "Intrusion.", "dialogue"),
         "graph": "urn:alphamini:kb-v3:source:" + "f"*64},
    ]


def test_grounded_unit_profile_structure_and_evidence():
    p = build_unit_profile(_chosen(), _rows())
    assert p["schema_version"] == VERSION
    assert p["title"] == "Our classroom"
    assert p["grade"] == 4 and p["volume"] == 1 and p["unit"] == 7
    assert [x["number"] for x in p["lessons"]] == [1, 2, 3]
    assert [x["word"] for x in p["vocabulary"]] == ["book", "chair"]
    assert {x["code"] for x in p["learning_objectives"]} >= {
        "ask_possession", "tell_possession", "ask_quantity",
    }
    assert "How many books do you have?" in [
        x["text"] for x in p["language_examples"]
    ]
    assert not any("_" in x["text"] or "..." in x["text"]
                   for x in p["language_examples"])
    assert p["coverage"]["text_only"] is True
    assert p["coverage"]["status"] == "source_grounded_draft"
    assert p["source_block_count"] == len(_rows())-2
    assert p["source_graph"] == GRAPH
    assert all(
        ref["graph"] == GRAPH and 30 <= ref["page"] <= 35
        for key in ("vocabulary", "language_examples",
                    "learning_objectives", "learning_activities", "lessons")
        for item in p[key] for ref in item["evidence"]
    )
    for objective in p["learning_objectives"]:
        assert objective["status"] == "inferred_from_source_sentence"
        assert objective["evidence"]


def test_idempotent_atomic_upsert_and_rebuild_when_source_changes(tmp_path):
    first = build_unit_profile(_chosen(), _rows())
    path, created = persist_unit_profile(first, tmp_path)
    assert created and path.exists()
    assert json.loads(path.read_text(encoding="utf-8")) == first
    old_mtime = path.stat().st_mtime_ns
    again, changed = persist_unit_profile(first, tmp_path)
    assert again == path and changed is False
    assert path.stat().st_mtime_ns == old_mtime

    modified = _rows()
    modified.append(_row(35, 10, "We can sing.", "dialogue"))
    second = build_unit_profile(_chosen(), modified)
    assert second["content_sha256"] != first["content_sha256"]
    path2, changed2 = persist_unit_profile(second, tmp_path)
    assert path2 == path and changed2 is True
    assert json.loads(path.read_text(encoding="utf-8")) == second
    assert not (path.parent / (path.name + ".tmp")).exists()


def test_source_scope_guard_and_no_pdf_or_rdf_writes(tmp_path):
    source = _rows()
    broken = _chosen()
    broken["graph"] = "urn:not_a_source_graph"
    with pytest.raises(ValueError):
        build_unit_profile(broken, source)
    with pytest.raises(ValueError):
        persist_unit_profile({"source_graph":"bad","unit":7},tmp_path)
    p = build_unit_profile(_chosen(), source)
    _, _ = persist_unit_profile(p, tmp_path)
    assert len(list(tmp_path.rglob("*.json"))) == 1
    assert not list(tmp_path.rglob("*.ttl"))
    assert not list(tmp_path.rglob("*.pdf"))


def test_renderer_never_makes_unreferenced_objective():
    p = build_unit_profile(_chosen(), _rows())
    answer, rows = render_unit_profile(p)
    assert "Unit 7 – Our classroom" in answer
    assert "Hỏi và trả lời về số lượng" in answer
    assert "trang PDF" in answer
    assert "Lesson 1" in answer and "Lesson 2" in answer
    assert "Từ vựng" in answer
    assert "chưa phải mục tiêu chính thức" in answer
    assert all(row.get("graph") == GRAPH and row.get("block")
               and row.get("page") for row in rows)
    assert "Intrusion" not in answer
    assert "Teacher, I like football" not in answer


def test_no_vocabulary_in_text_does_not_invent_word_list():
    source = [r for r in _rows() if r["kind"] != "vocabulary"]
    p = build_unit_profile(_chosen(), source)
    assert p["vocabulary"] == []
    answer, _ = render_unit_profile(p)
    assert "Chưa xác minh được danh sách từ vựng" in answer
