"""Metamorphic QA Unit title lookup: works on *all registered sources*.

The test derives names and grade/volume/Unit numbers from actual indexed source
profiles. No answer map or textbook-specific title is embedded in production.
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import pytest

from src.question_answering.source_unit_reverse_title_v3 import (
    ReverseUnitTitleRequest,_title_matches,parse_reverse_unit_title_request,
)
from src.question_answering.source_unit_title_v3 import _fold


ROOT=Path(__file__).resolve().parents[1]


def _source_profiles():
    manifest=json.loads((ROOT/"data/collections/official_sources.json").read_text("utf8"))
    books=manifest["sources"]
    assert len(books)==16
    rows=[]
    for book in books:
        directory=ROOT/"data/working/unit_profiles_v1"/book["source_sha256"]
        files=sorted(directory.glob("unit-*.json"))
        assert files,book
        for f in files[:2]:
            p=json.loads(f.read_text("utf8"))
            assert (p["grade"],p["volume"],p["source_graph"])==(
                book["grade"],book["volume"],"urn:alphamini:kb-v3:source:"+book["source_sha256"]
            )
            rows.append({
                "grade":str(book["grade"]),"volume":str(book["volume"]),
                "unit_number":str(p["unit"]),
                "unit_title":str(p["title"]),
            })
    assert len(rows)==32
    return rows


@pytest.mark.parametrize("row",_source_profiles(),ids=lambda x:(
    f"g{x['grade']}-v{x['volume']}-u{x['unit_number']}"
))
def test_exact_complete_unit_heading_is_recovered_with_its_source(row):
    question=f"{row['unit_title']} học về điều gì và là Unit mấy của lớp mấy?"
    req=parse_reverse_unit_title_request(question)
    assert req is not None,question
    assert req.include_overview,question
    matched=_title_matches(question,req,_source_profiles())
    assert row in matched, (question,req,matched)
    title=_fold(row["unit_title"])
    assert all(_fold(x["unit_title"])==title for x in matched)


def test_duplicate_titles_keep_all_registered_books_not_first_only():
    rows=_source_profiles()
    by_title=defaultdict(list)
    for row in rows:
        by_title[_fold(row["unit_title"])].append(row)
    duplicates=[items for items in by_title.values() if len(items)>=2]
    # If current 32 source cases have no duplicates, exercise independent
    # synthetic duplicated title with arbitrary books, without changing prod.
    if not duplicates:
        duplicates=[[dict(rows[0]),{**rows[0],"grade":"12","volume":"1"}]]
    for items in duplicates:
        title=items[0]["unit_title"]
        query=f"{title} học về cái gì và là Unit mấy của lớp mấy?"
        req=parse_reverse_unit_title_request(query)
        matches=_title_matches(query,req,items)
        assert len(matches)==len(items)


def test_quoted_unknown_title_cannot_fuzzy_match_real_source():
    rows=_source_profiles()
    title=rows[0]["unit_title"]
    question=f'"{title} fictional addition" là Unit mấy của lớp mấy?'
    req=parse_reverse_unit_title_request(question)
    assert req is not None and req.explicit_titles
    assert _title_matches(question,req,rows)==[]


def test_shared_vietnamese_fold_d_stroke_is_not_dropped():
    assert _fold("học về điều gì")=="hoc ve dieu gi"
    assert _fold("đọc và đối chiếu")=="doc va doi chieu"
