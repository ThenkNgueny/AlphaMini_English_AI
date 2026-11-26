"""Regression for duplicate Unit-TITLE groups, NOT duplicated Unit rows.

Every actual title is fetched from Fuseki; fabricated test data deliberately
uses unseen titles to prove that no production title list was hardcoded.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.question_answering.source_unit_duplicate_groups_v1 import (
    DuplicateUnitGroupRequest,
    parse_duplicate_unit_groups,
    verified_duplicate_groups,
)
from src.question_answering.source_unit_reverse_title_v3 import _compact
from src.question_answering.source_unit_catalogue_v3 import answer_source_unit_catalogue
from src.question_answering.entity_linker import EntityLinkingResult
from src.question_answering.intent_classifier import IntentDecision
from src.web import db as webdb
from src.web.app import app
from src.web.qa_backend_v3 import create_web_qa
from src.question_answering.service import ConversationContext


@pytest.mark.parametrize("question, count, scope", [
    ("Đưa cho tui 2 nhóm unit có tên giống trong 12 lớp", 2, ()),
    ("Cho 2 nhóm có các Unit trùng tên ở 12 lớp", 2, ()),
    ("Tìm hai nhóm Unit có tên trùng nhau trong 12 lớp", 2, ()),
    ("Liệt kê 3 nhóm Unit cùng tên giữa các lớp", 3, ()),
    ("Cho tui 1 nhóm bài học có tên giống nhau", 1, ()),
    ("Tìm ba nhóm Unit tên giống nhau từ lớp 1 đến lớp 6", 3,
     (1, 2, 3, 4, 5, 6)),
    ("Tìm 2 nhóm Unit tên giống nhau lớp 4 và lớp 6", 2, (4, 6)),
    ("Liệt kê những Unit cùng tên giữa các lớp", None, ()),
    ("List 2 groups of Units with the same title across all grades", 2, ()),
])
def test_parse_group_count_not_unit_count_or_grade(question, count, scope):
    request = parse_duplicate_unit_groups(question)
    assert request is not None
    assert request.limit == count
    assert request.grades == scope


@pytest.mark.parametrize("question", [
    "Tên Unit 7 của 12 lớp",
    "Tìm từ red xuất hiện ở Unit nào trong 12 lớp",
    "2 nhóm từ vựng cùng tên trong 12 lớp",
    "Liệt kê 2 Unit lớp 3",
    "Unit 2 lớp 12 có tên gì?",
    "At the lake là Unit mấy lớp nào?",
    '"OURTETHOLIDAY" là Unit mấy lớp nào, dạy về gì?',
    "Cả 2",
    "List the vocabulary in Unit 1 Grade 4",
])
def test_negative_intents_are_not_reclassified(question):
    assert parse_duplicate_unit_groups(question) is None


class _Book:
    def __init__(self, grade, volume):
        self.grade = grade
        self.volume = volume


class _Index:
    def __init__(self, books):
        self.dataset_books = books
        self.dataset_graphs = list(books)


def _row(grade, volume, number, title, block=None):
    graph = f"urn:alphamini:kb-v3:source:{grade:064x}"
    return dict(
        grade=str(grade), volume=str(volume), unit_number=str(number),
        page=str(number * 4), unit_title=title, graph=graph,
        block=block or f"d{grade:032x}-p0020-b0001",
    )


def _fake_index(rows):
    return _Index({
        row["graph"]: [_Book(int(row["grade"]), int(row["volume"]))]
        for row in rows
    })


def test_unseen_title_groups_are_data_driven_and_do_not_match_substrings():
    rows = [
        _row(1, 1, 2, "Quantum Rainbows"),
        _row(3, 1, 7, "QUANTUMRAINBOWS"),
        _row(6, 1, 9, "Quantum Rainbows!"),
        _row(2, 1, 4, "The Red Fox"),
        _row(5, 2, 2, "The Red Fox"),
        _row(9, 1, 3, "Red Fox"),
        _row(8, 1, 1, "Planet Mystery"),
    ]
    groups = verified_duplicate_groups(rows, _fake_index(rows))
    assert len(groups) == 2
    assert len(groups[0]) == 3  # three grades in one group
    assert {_compact(x["unit_title"]) for x in groups[0]} == {"quantumrainbows"}
    assert len(groups[1]) == 2
    assert {_compact(x["unit_title"]) for x in groups[1]} == {"theredfox"}
    assert all("Red Fox" != x["unit_title"] for group in groups for x in group)
    # A group must contain at least 2 distinct grades: the same grade
    # repeated in two volumes alone is NOT a cross-grade duplicate.
    one_grade = [_row(5, 1, 3, "Solar Engine"),
                 _row(5, 2, 11, "Solar Engine")]
    other_index = _Index({one_grade[0]["graph"]: [_Book(5, 1)]})
    assert verified_duplicate_groups(one_grade, other_index) == []


def test_invalid_untrusted_or_duplicate_source_cannot_create_fake_groups():
    rows = [
        _row(1, 1, 1, "Autumn Wind"),
        _row(2, 1, 3, "Autumn Wind"),
    ]
    rows[1]["graph"] = "https://unverified.example/graph"
    assert not verified_duplicate_groups(rows, _fake_index(rows))
    rows[1]["graph"] = f"urn:alphamini:kb-v3:source:{2:064x}"
    rows[1]["block"] = "bad-block"
    assert not verified_duplicate_groups(rows, _fake_index(rows))
    rows[1]["block"] = f"d{2:032x}-p0020-b0001"
    assert len(verified_duplicate_groups(rows, _fake_index(rows))) == 1


@pytest.fixture(scope="module")
def actual_unit_catalogue():
    service = create_web_qa(ConversationContext()).service
    entities = EntityLinkingResult()
    entities.all_requested = True
    answer = answer_source_unit_catalogue(
        service, "Liệt kê tất cả các Unit có nguồn PDF",
        entities=entities, intent=IntentDecision("LIST_UNITS", .99, "test"),
    )
    assert answer.error is None
    assert len(answer.rows) == 170
    assert {int(x["grade"]) for x in answer.rows} == set(range(1, 13))
    return answer.rows, service._graph_index()


def test_actual_170_units_are_grouped_without_hardcoded_names(actual_unit_catalogue):
    rows, index = actual_unit_catalogue
    groups = verified_duplicate_groups(rows, index)
    # Independent grouping oracle: identical normalized full headings only,
    # with >=2 different grades; not partial word overlap.
    oracle = defaultdict(set)
    for item in rows:
        if item.get("unit_title") and item.get("block"):
            oracle[_compact(item["unit_title"])].add(int(item["grade"]))
    expected = {k for k, values in oracle.items() if len(values) >= 2}
    actual = {_compact(g[0]["unit_title"]) for g in groups}
    assert actual == expected
    assert len(groups) == 8
    assert all(len({r["grade"] for r in group}) >= 2 for group in groups)
    assert all(r["graph"] and r["block"] and r["page"]
               for group in groups for r in group)
    # Same algorithm with a strict grade window excludes groups requiring
    # grades outside that window.
    scoped = verified_duplicate_groups(rows, index, grades=(5, 6))
    assert all({int(x["grade"]) for x in group} <= {5, 6}
               for group in scoped)
    assert len(scoped) < len(groups)


def test_real_api_returns_exactly_two_groups_with_all_members(
        tmp_path, monkeypatch):
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "groups.sqlite")
    monkeypatch.setenv("ALPHAMINI_SOURCE_PDF_ROOT",
                       str(tmp_path / "deleted-TaiLieu"))
    with TestClient(app) as client:
        question = "Đưa cho tui 2 nhóm unit có tên giống trong 12 lớp"
        r = client.post("/api/chat", json={
            "question": question, "kb_enabled": True,
            "rag_enabled": True, "ollama_enabled": False,
        })
        assert r.status_code == 200
        d = r.json()
        assert d["intent"] == "LIST_DUPLICATE_UNIT_TITLES"
        assert d["error"] is None
        groups = defaultdict(list)
        for row in d["rows"]:
            groups[row["group_number"]].append(row)
        assert sorted(groups) == ["1", "2"]
        assert len(d["rows"]) > 2  # groups, not two individual source rows
        assert len(groups["1"]) >= len(groups["2"]) >= 2
        assert all(len({r["grade"] for r in g}) >= 2
                   for g in groups.values())
        assert "Hiển thị 2 nhóm" in d["answer_text"]
        assert all(r["graph"] and r["block"] and r["page"]
                   for r in d["rows"])
        assert d["source_mode"] == "kb_rag"


def test_counted_and_uncounted_group_queries_keep_distinct_scopes(
        tmp_path, monkeypatch):
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "variants.sqlite")
    with TestClient(app) as client:
        texts = [
            "Liệt kê các Unit cùng tên giữa các lớp",
            "Đưa cho tui 2 nhóm unit có tên giống trong 12 lớp",
            "Cho tui 3 nhóm Unit trùng tên trong 12 lớp",
            "Liệt kê các nhóm Unit cùng tên từ lớp 1 đến lớp 2",
        ]
        seen = []
        for question in texts:
            r = client.post("/api/chat", json={
                "question": question,
                "kb_enabled": True, "rag_enabled": False,
                "ollama_enabled": False,
            })
            assert r.status_code == 200
            d = r.json()
            assert d["intent"] == "LIST_DUPLICATE_UNIT_TITLES"
            assert d["error"] is None
            groups = {x["group_number"] for x in d["rows"]}
            seen.append((len(groups), d))
        assert seen[0][0] == 8
        assert seen[1][0] == 2
        assert seen[2][0] == 3
        assert seen[3][0] == 3
        assert all(int(x["grade"]) <= 2 for x in seen[3][1]["rows"])


def test_12_grade_count_is_not_grade_12_and_incomplete_grade_scope_is_error(
        tmp_path, monkeypatch):
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "grades.sqlite")
    with TestClient(app) as client:
        res = client.post("/api/chat", json={
            "question": "Đưa 2 nhóm Unit có tên giống ở lớp 12",
            "kb_enabled": True, "rag_enabled": False,
            "ollama_enabled": False,
        })
        d = res.json()
        assert d["intent"] == "LIST_DUPLICATE_UNIT_TITLES"
        assert d["error"] == "no_duplicate_unit_title_groups"
        assert not d["rows"]
        bad = client.post("/api/chat", json={
            "question": "Đưa 2 nhóm Unit trùng tên trong 5 lớp",
            "kb_enabled": True, "rag_enabled": False,
            "ollama_enabled": False,
        }).json()
        assert bad["intent"] == "LIST_DUPLICATE_UNIT_TITLES"
        assert bad["error"] == "ambiguous_duplicate_unit_grade_scope"
        assert not bad["rows"]
