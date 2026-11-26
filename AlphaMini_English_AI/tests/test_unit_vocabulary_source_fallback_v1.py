"""Unit summary must use 5+ authentic same-Unit lexical candidates when present."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.question_answering.unit_lexical_facets_v1 import unit_vocabulary_candidates
from src.question_answering.unit_understanding_v1 import render_unit_profile_compact

_CASES = (
    ("16c56ba97ee9c2a2602a50f793865a0ea3a5eda8d0fb991b840efc6cb0ba0a4c", 1, 1, {"playground", "school", "ball", "bike", "book"}),
    ("c5d6f203b865e84b180657af8f572b404bb05687af863f82c3316c38006d6b67", 6, 11, {"heritage", "cultural", "architecture", "ancient", "folk"}),
)


@pytest.mark.parametrize("sha,unit,grade,expected", _CASES)
def test_source_scoped_five_words_each_unit(sha, unit, grade, expected):
    profile = json.loads((Path("data/working/unit_profiles_v1")/sha/f"unit-{unit:02d}.json").read_text(encoding="utf8"))
    assert profile["grade"] == grade
    words = unit_vocabulary_candidates(profile, maximum=9)
    assert len(words) >= 5
    assert expected.issubset({item["word"] for item in words})
    for item in words:
        assert item["source"]["graph"] == profile["source_graph"]
        if item["source_status"] == "unit_source_vocabulary_or_example":
            assert int(profile["pdf_pages"]["start"]) <= int(item["source"]["page"]) < int(profile["pdf_pages"]["exclusive_end"])
    answer, evidence = render_unit_profile_compact(profile)
    assert "**Từ vựng trong Unit:**" in answer
    assert answer.count("\n- **") >= 5
    assert "chưa đủ" not in answer.casefold()
    assert "nguồn văn bản hiện có" not in answer.casefold()
    assert "SourceBlock:" not in answer
    assert evidence


def test_unit1_lexicon_has_no_other_grade_11_heritage_words():
    sha = _CASES[0][0]
    p = json.loads((Path("data/working/unit_profiles_v1")/sha/"unit-01.json").read_text(encoding="utf8"))
    actual = {x["word"] for x in unit_vocabulary_candidates(p)}
    assert "heritage" not in actual
    assert "architecture" not in actual


def test_unit_title_ocr_garbage_not_treated_as_word():
    sha = "bb317b4d66d05bb1a25fd291daa617ee60434a5b67100267e1e3919b7cfdaa92"
    p = json.loads((Path("data/working/unit_profiles_v1")/sha/"unit-06.json").read_text(encoding="utf8"))
    words = {x["word"] for x in unit_vocabulary_candidates(p, maximum=15)}
    assert "ourtetholiday" not in words
    assert {"firework", "behave", "throw", "strike"}.issubset(words)


def test_hyphenated_english_word_from_unit_sentence_is_retained():
    from src.ingestion.grade_collections import build_collections
    from src.question_answering.unit_understanding_v1 import render_unit_profile_compact
    source = next(c for g in build_collections()["collections"]
                  if g["grade"] == 2 for c in g["children"] if c["volume"] == 1)
    path = Path("data/working/unit_profiles_v1") / source["source_sha256"] / "unit-09.json"
    profile = json.loads(path.read_text(encoding="utf8"))
    answer, evidence = render_unit_profile_compact(profile)
    assert "**yo-yos**" in answer
    assert answer.count("\n- **") >= 5
    assert "**yogurt**" in answer and "**yams**" in answer
    assert evidence
