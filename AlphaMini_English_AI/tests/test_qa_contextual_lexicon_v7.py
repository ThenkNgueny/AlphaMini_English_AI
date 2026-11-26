"""Contextual missing Vietnamese glosses are LLM-only and source-anchored."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

from scripts.build_contextual_qa_glosses_v7 import build,OUTPUT
from src.question_answering import unit_contextual_lexicon_v7 as ctx
from src.question_answering.unit_source_glossary_v2 import book_wordlist_meanings
from src.question_answering.unit_lexical_facets_v1 import unit_vocabulary_candidates
from src.question_answering.unit_understanding_v1 import render_unit_profile_compact

ROOT=Path(__file__).resolve().parents[1]


def profile(grade,volume,unit):
    matches=[]
    for path in (ROOT/"data/working/unit_profiles_v1").glob(f"*/unit-{unit:02d}.json"):
        candidate=json.loads(path.read_text("utf8"))
        if (candidate["grade"],candidate["volume"],candidate["unit"])==(grade,volume,unit):
            matches.append(candidate)
    assert len(matches)==1
    return matches[0]


def selected(profile):
    words=unit_vocabulary_candidates(profile,maximum=12)
    return words,book_wordlist_meanings(profile,words)


def test_model_only_repair_is_not_printed_wordlist_or_human_gold():
    data=json.loads(OUTPUT.read_text("utf8"))
    assert data["human_gold"] is False
    assert data["production_modified"] is False
    assert data["official_source_books_verified"]==16
    assert data["input_unresolved_missing"]==199
    assert data["accepted_count"]+data["still_unresolved"]==199
    assert data["accepted_count"]>100
    for entry in data["items"]:
        assert entry["independent_human_gold"] is False
        assert entry["model_only"] is True
        assert entry["origin"]=="GPT6_CONTEXTUAL_VI_MEANING_NOT_PRINTED_WORDLIST"
        assert len(entry["source_dataset_sha256"])==64


def test_generic_unit_grade3_bilingual_words_from_exact_unit_sentences():
    p=profile(3,1,5)
    words,book=selected(p)
    found=ctx.contextual_source_meanings(p,words,book)
    for term,vi in {
        "cooking":"nấu ăn","painting":"vẽ tranh","dancing":"nhảy múa",
        "drawing":"vẽ","like":"thích","walking":"đi bộ"
    }.items():
        assert found[term]["meaning_vi"]==vi
    answer,_=render_unit_profile_compact(p,use_model=False)
    for expected in ("**cooking** — nấu ăn","**painting** — vẽ tranh",
                     "**dancing** — nhảy múa","**like** — thích"):
        assert expected in answer
    assert "**like** — giống như" not in answer
    assert "chưa duyệt" not in answer


def test_modal_may_not_translated_as_month_may():
    p=profile(10,1,6)
    words,book=selected(p)
    row=ctx.contextual_source_meanings(p,words,book)
    assert row["may"]["meaning_vi"]=="có thể"
    answer,_=render_unit_profile_compact(p,use_model=False)
    assert "**may** — có thể" in answer
    assert "**may** — tháng Năm" not in answer


def test_malformed_unit_sha_fails_closed():
    p=profile(3,1,5)
    words,book=selected(p)
    bad={**p,"source_graph":"urn:alphamini:kb-v3:source:"+"f"*64}
    assert ctx.contextual_source_meanings(bad,words,book)=={}
    bad={**p,"content_sha256":"0"*64}
    assert ctx.contextual_source_meanings(bad,words,book)=={}


def test_modified_source_block_or_context_fails_closed(monkeypatch):
    p=profile(3,1,5)
    words,book=selected(p)
    altered=deepcopy(words)
    for word in altered:
        if word["word"].casefold()=="cooking":
            word["source"]["block"]="fake-block"
    assert "cooking" not in ctx.contextual_source_meanings(p,altered,book)
    original=ctx._rows
    def fake_rows(*args):
        groups=deepcopy(original(*args))
        sha=p["source_graph"].rsplit(":",1)[-1]
        for item in groups[sha]:
            if item["word"]=="cooking" and item["unit"]==p["unit"]:
                item["context_sentence_sha256"]="0"*64
        return groups
    monkeypatch.setattr(ctx,"_rows",fake_rows)
    assert "cooking" not in ctx.contextual_source_meanings(p,words,book)


def test_printed_pdf_meaning_remains_higher_priority():
    p=profile(5,1,3)
    answer,_=render_unit_profile_compact(p,use_model=False)
    assert "**friendly** — thân thiện" in answer
    assert "**helpful** — hay giúp đỡ, tốt bụng" in answer
    assert "lục bát" not in answer


def test_ledger_rebuild_is_deterministic_and_offline():
    reference=json.loads(OUTPUT.read_text("utf8"))
    now=build()
    assert now["accepted_count"]==reference["accepted_count"]
    assert [(x["request_id"],x["meaning_vi"]) for x in now["items"]]==[
        (x["request_id"],x["meaning_vi"]) for x in reference["items"]
    ]
