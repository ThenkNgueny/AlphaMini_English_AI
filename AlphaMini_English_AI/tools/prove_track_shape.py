#!/usr/bin/env python3
"""Prove that a Track under a Lesson without a Unit ancestor violates the shape.

This is the evidence for changing the two legacy regression tests that
asserted such a Track is published: the graph they describe cannot satisfy
``ex:TrackShape`` (``ex:partOfUnit`` -> ``ex:Unit`` is minCount 1), so
publishing it makes the whole Dataset fail the SHACL gate.

Read-only — builds graphs in memory, validates them with pyshacl.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rdflib import Graph, Literal, RDF, RDFS, URIRef  # noqa: E402

from src.kb.pipeline import _run_shacl  # noqa: E402
from src.structure.class_router import (  # noqa: E402
    ONTOLOGY_NS,
    RESOURCE_NS,
    route_headings_with_stats,
)
from src.structure.heading_detector import HeadingEvent  # noqa: E402
from src.mapping.triple_builder import build_triples  # noqa: E402


def _ev(page: int, ro: int, classification: str, label: str, key: str) -> HeadingEvent:
    return HeadingEvent(
        page_number=page,
        block_id=f"b{page}-{ro}",
        reading_order=ro,
        classification=classification,
        canonical_key=f"{classification}-{key.lower()}",
        canonical_label_en=label,
        canonical_label_vi=None,
        stable_key=key,
        raw_text=label,
        cleaned_text=label,
        confidence=0.95,
        ocr_corrected=False,
    )


def build(events) -> Graph:
    nodes, stats = route_headings_with_stats(events)
    return build_triples(nodes, [], placement=stats.get("placement") or {})


def report(name: str, g: Graph) -> None:
    r = _run_shacl(g)
    print(f"   {name}: triples={len(g)} conforms={r.get('conforms')} "
          f"violations={r.get('violation_count')}")
    for v in r.get("violations") or []:
        print(f"     - {v.get('focusNode')} | {v.get('resultPath')} | "
              f"{v.get('sourceConstraintComponent')}")


def main() -> int:
    print("== case 1: Track under a Lesson, no Unit ancestor ==")
    g1 = build([
        _ev(35, 1, "lesson", "Lesson 1", "GS-LESSON-1"),
        _ev(35, 2, "track", "Track", "GS-TRACK-P0035-R0002"),
    ])
    report("graph", g1)

    print("\n== case 2: Track under a Lesson under a Unit ==")
    g2 = build([
        _ev(35, 0, "unit", "Unit 1", "GS-UNIT-1"),
        _ev(35, 1, "lesson", "Lesson 1", "GS-LESSON-1"),
        _ev(35, 2, "track", "Track", "GS-TRACK-P0035-R0002"),
    ])
    report("graph", g2)

    print("\n== case 3: same as case 2 but WITHOUT the placement map (legacy path) ==")
    from src.structure.class_router import route_headings

    nodes = route_headings([
        _ev(35, 0, "unit", "Unit 1", "GS-UNIT-1"),
        _ev(35, 1, "lesson", "Lesson 1", "GS-LESSON-1"),
        _ev(35, 2, "track", "Track", "GS-TRACK-P0035-R0002"),
    ])
    g3 = build_triples(nodes, [])
    report("graph", g3)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
