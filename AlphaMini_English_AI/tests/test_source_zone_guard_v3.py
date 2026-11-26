"""Contextual heading guards prevent real G4 mapping false merges.

The canonical JSON and SourceBlock provenance are NEVER modified by these
guards; only their erroneous structural reclassification is filtered.
"""
import json
from pathlib import Path

from src.structure.heading_detector import detect_headings_with_context
from src.structure.source_zone_guard_v3 import (
    book_map_pages,wordlist_zone_pages,false_unit_inside_lesson,
)


def _real_g4_1():
    path=Path("data/datasets/ds-363b9c046091818d/dataset.json")
    data=json.loads(path.read_text(encoding="utf-8"))
    return [dict(b,page_number=p["page_number"])
            for p in data["pages"] for b in p["blocks"]]


def test_book_map_semantic_gate_finds_real_page_seven_but_not_exercise_grids():
    blocks=_real_g4_1()
    indexes=book_map_pages(blocks)
    assert 7 in indexes
    assert 65 not in indexes
    assert 66 not in indexes
    assert 68 not in indexes


def test_real_wordlist_never_promotes_word_story_or_phonetics_to_structure():
    blocks=_real_g4_1()
    zones=wordlist_zone_pages(blocks)
    assert {80,81,82} <= zones
    events,_=detect_headings_with_context(blocks)
    assert any(e.classification=="wordlist" and e.page_number==80 for e in events)
    assert not any(e.classification=="story" and e.page_number==82 for e in events)
    assert not any(e.page_number==7 and e.classification in
                   {"unit","review","lesson"} for e in events)


def test_real_grade_five_inline_unit_caption_does_not_reset_lesson():
    data=json.loads(Path("data/datasets/ds-9d116addc2d7f578/dataset.json").read_text(encoding="utf-8"))
    blocks=[dict(b,page_number=p["page_number"]) for p in data["pages"] for b in p["blocks"]]
    events,context=detect_headings_with_context(blocks)
    assert context.get(58)==8 and context.get(59)==8
    assert len([e for e in events if e.classification=="unit" and e.page_number==58])==1
    assert len([e for e in events if e.classification=="track" and e.page_number==58])>=2


def test_visual_unit_callout_inside_lesson_is_not_new_unit_boundary():
    blocks=_real_g4_1()
    callout=next(b for b in blocks if b["page_number"]==62
                 and b["normalized_text"]=="Unit 8")
    assert false_unit_inside_lesson(callout,[b for b in blocks if b["page_number"]==62])
    events,_=detect_headings_with_context(blocks)
    assert not any(e.page_number==62 and e.classification=="unit"
                   and e.raw_text=="Unit 8" for e in events)
    assert any(e.page_number==63 and e.classification=="project" for e in events)
