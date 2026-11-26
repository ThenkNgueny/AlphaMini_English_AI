"""QA model lexical overlay v5: source SHA, PDF, Dataset, Unit/Block gates."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest

from src.question_answering import unit_lexical_corroboration_v5 as loader
from src.question_answering.unit_understanding_v1 import render_unit_profile_compact
from src.question_answering.unit_lexical_facets_v1 import unit_vocabulary_candidates
from src.question_answering.unit_source_glossary_v2 import book_wordlist_meanings
from scripts.build_qa_llm_source_overlay_v5 import make_overlay

ROOT=Path(__file__).resolve().parents[1]


def _grade_unit(grade,vol,unit):
    paths=list((ROOT/"data/working/unit_profiles_v1").glob(f"*/unit-{unit:02d}.json"))
    found=[]
    for path in paths:
        profile=json.loads(path.read_text("utf8"))
        if (profile["grade"],profile["volume"],profile["unit"])==(grade,vol,unit):
            found.append(profile)
    assert len(found)==1
    return found[0]


def _rows(profile):
    selected=unit_vocabulary_candidates(profile,maximum=12)
    return selected,book_wordlist_meanings(profile,selected)


def test_model_and_source_overlay_has_two_independent_physical_wordlists():
    report=json.loads((ROOT/loader.PATH).read_text("utf8"))
    assert report["human_gold"] is False
    assert report["accepted_count"]>=20
    for entry in report["accepted"]:
        assert entry["human_gold"] is False
        shas={s["source_sha256"] for s in entry["source_evidence"]}
        assert len(shas)>=2
        assert all(len(s["dataset_sha256"])==64 for s in entry["source_evidence"])


def test_reader_recovers_same_en_headword_in_multiple_units_without_hardcode():
    p=_grade_unit(1,1,2)
    selected,gloss=_rows(p)
    result=loader.source_correlated_model_meanings(p,selected,gloss)
    assert result["cake"]["meaning_vi"]=="cái bánh"
    assert result["cat"]["meaning_vi"]=="con mèo"
    assert result["car"]["meaning_vi"]=="xe ô tô"
    answer,_=render_unit_profile_compact(p,use_model=False)
    assert "**cake** — cái bánh" in answer
    assert "**cat** — con mèo" in answer
    assert "**car** — xe ô tô" in answer


def test_recovered_headword_is_bound_to_current_unit_sourceblock():
    p=_grade_unit(3,1,4)
    selected,gloss=_rows(p)
    result=loader.source_correlated_model_meanings(p,selected,gloss)
    assert result["hair"]["meaning_vi"]=="tóc"
    mutated=deepcopy(selected)
    for row in mutated:
        if row["word"].casefold()=="hair":
            row["source"]["block"]="invented-block"
    assert "hair" not in loader.source_correlated_model_meanings(p,mutated,gloss)
    broken={**p,"source_graph":"urn:alphamini:kb-v3:source:"+"f"*64}
    assert loader.source_correlated_model_meanings(broken,selected,gloss)=={}


def test_tampered_supporting_dataset_hash_fails_closed(monkeypatch):
    p=_grade_unit(1,1,2)
    selected,gloss=_rows(p)
    real=loader._overlay
    payload=deepcopy(real(
        str(ROOT/loader.PATH),
        (ROOT/loader.PATH).stat().st_size,
        (ROOT/loader.PATH).stat().st_mtime_ns,
    ))
    payload["cat"]["source_evidence"][0]["dataset_sha256"]="0"*64
    monkeypatch.setattr(loader,"_overlay",lambda *args:payload)
    result=loader.source_correlated_model_meanings(p,selected,gloss)
    assert "cat" not in result


def test_model_shadow_is_not_promoted_to_production():
    p=ROOT/"data/reports/qa/reviewed_vocab_promotion_live_20261124.json"
    state=json.loads(p.read_text("utf8"))
    assert state["independently_approved"]==0
    assert not state["canonical_updated"]
    assert not state["dataset_updated"]
    assert not state["fuseki_updated"]


def test_builder_is_deterministic_in_selected_meanings_and_non_gold():
    snapshot=json.loads((ROOT/loader.PATH).read_text("utf8"))
    # Offline sources can be independently inspected again; no Ollama call.
    regenerated=make_overlay()
    assert regenerated["human_gold"] is False
    assert [(x["word"],x["meaning_vi"]) for x in regenerated["accepted"]]==[
        (x["word"],x["meaning_vi"]) for x in snapshot["accepted"]
    ]
