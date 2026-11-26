#!/usr/bin/env python
"""Chứng minh lỗi tiềm ẩn: dạng "Track <số>" không được heading detector nhận.

heading_detector.RE_TRACK = ``^\\s*Track\\s*$`` — chỉ khớp "Track" trần.
entity_extractor.RE_TRACK khớp cả "Track 7".

⇒ một dòng "Track 7" **không** bị heading detector tiêu thụ ⇒ đi qua
entity path ⇒ sinh instance ``ex:Track`` mà không có ``ex:belongsTo``
(TrackShape đòi minCount 1) ⇒ vi phạm shape.

Câu hỏi đo: dòng "Track 7" có thật sự sinh ra một ``ex:Track`` thiếu
``ex:belongsTo`` không?  Read-only, in-memory.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rdflib import Graph, RDF, URIRef  # noqa: E402

from src.kb.pipeline import _run_shacl  # noqa: E402
from src.mapping.entity_extractor import extract_entities_with_stats  # noqa: E402
from src.mapping.linking import link  # noqa: E402
from src.mapping.triple_builder import build_triples  # noqa: E402
from src.structure.class_router import route_headings_with_stats  # noqa: E402
from src.structure.heading_detector import detect_headings_with_context  # noqa: E402

ONT = "https://alphamini.edu.vn/ontology#"


def _blk(bid: str, page: int, ro: int, text: str) -> dict:
    y = 100.0 + ro * 30.0
    return {
        "block_id": bid,
        "block_type": "TextBlock",
        "raw_text": text,
        "normalized_text": text,
        "text": text,
        "assembled_text": text,
        "page_number": page,
        "source_page": page,
        "document_id": "b" * 64,
        "quality": {"confidence": 0.9},
        "layout": {
            "reading_order": ro,
            "page_height": 1000.0,
            "bbox": [100.0, y, 900.0, y, 900.0, y + 20.0, 100.0, y + 20.0],
        },
    }


def _build(blocks: list[dict]) -> tuple[Graph, int]:
    events, unit_context = detect_headings_with_context(blocks)
    pages = sorted({int(b.get("page_number", 0) or 0) for b in blocks})
    nodes, route_stats = route_headings_with_stats(
        events, unit_context=unit_context, pages=pages, total_pages=len(pages)
    )
    entities, _ = extract_entities_with_stats(blocks)
    nodes, entities = link(nodes, entities, unit_context)
    g = build_triples(
        nodes, entities, placement=route_stats.get("placement") or {}
    )
    return g, len(entities)


def main() -> int:
    for label, track_text in (("bare 'Track'", "Track"), ("numbered 'Track 7'", "Track 7")):
        blocks = [
            _blk("b1", 12, 0, "UNIT 1"),
            _blk("b2", 12, 1, "Lesson 1"),
            _blk("b3", 12, 2, track_text),
        ]
        g, n_ent = _build(blocks)
        tracks = set(g.subjects(RDF.type, URIRef(ONT + "Track")))
        res = _run_shacl(g)
        viol = [
            v for v in (res.get("violations") or [])
            if str(v.get("focusNode", "")) in {str(t) for t in tracks}
        ]
        print(f"\n=== {label}")
        print(f"   entities={n_ent}  ex:Track instances={len(tracks)}")
        for t in tracks:
            has_bt = (t, URIRef(ONT + "belongsTo"), None) in g
            has_pu = (t, URIRef(ONT + "partOfUnit"), None) in g
            print(f"   {t}  belongsTo={has_bt}  partOfUnit={has_pu}")
        print(f"   SHACL: conforms={res.get('conforms')} "
              f"violations={res.get('violation_count')} track_violations={len(viol)}")
        for v in viol:
            print(f"     - {v.get('focusNode')} | {v.get('resultPath')} | "
                  f"{v.get('sourceConstraintComponent')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
