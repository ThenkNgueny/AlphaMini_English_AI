#!/usr/bin/env python
"""Bằng chứng cấp graph cho Fix #1: Track vẫn còn trong RDF graph.

Câu hỏi: sau khi entity extractor bỏ các block mà heading detector đã
tiêu thụ, các Track còn được publish trong graph không, và chúng có
thoả ``ex:TrackShape`` không?

Cách đo: chạy đúng chuỗi bước của pipeline (detect → route → extract
→ link → build_triples) trên từng canonical store, rồi:

  1. đếm instance ``rdf:type ex:Track`` trong graph
  2. đếm Track thiếu ``ex:partOfUnit`` / ``ex:belongsTo`` / ``ex:sourcePage``
  3. validate bằng pyshacl và báo violation

Read-only — không ghi file, không publish.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rdflib import Graph, RDF, URIRef  # noqa: E402

from src.structure.heading_detector import detect_headings_with_context  # noqa: E402
from src.structure.class_router import route_headings_with_stats  # noqa: E402
from src.mapping.entity_extractor import extract_entities_with_stats  # noqa: E402
from src.mapping.linking import link  # noqa: E402
from src.mapping.triple_builder import build_triples  # noqa: E402
from src.kb.pipeline import _build_provenance, _run_shacl  # noqa: E402

ONT = "https://alphamini.edu.vn/ontology#"
STORES = ROOT / "data" / "canonical"


def _blocks_of(store: Path) -> list[dict]:
    cj = store / "canonical.json"
    if cj.exists():
        data = json.loads(cj.read_text(encoding="utf-8"))
        blocks = data.get("blocks") if isinstance(data, dict) else None
        if blocks:
            return blocks
    bj = store / "blocks.jsonl"
    if bj.exists():
        return [
            json.loads(line)
            for line in bj.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    return []


def main() -> int:
    stores = sorted(p for p in STORES.iterdir() if p.is_dir()) if STORES.exists() else []
    if not stores:
        print("no canonical stores")
        return 0

    totals = Counter()
    all_violations = []

    for store in stores:
        blocks = _blocks_of(store)
        if not blocks:
            continue
        events, unit_context = detect_headings_with_context(blocks)
        pages = sorted({int(b.get("page_number", 0) or 0) for b in blocks})
        nodes, route_stats = route_headings_with_stats(
            events, unit_context=unit_context, pages=pages, total_pages=len(pages)
        )
        entities, _ = extract_entities_with_stats(blocks)
        nodes, entities = link(nodes, entities, unit_context)
        provenance = _build_provenance(blocks, store.name, pdf_filename=None)
        graph = build_triples(
            nodes,
            entities,
            provenance=provenance,
            placement=route_stats.get("placement") or {},
        )
        graph += provenance.graph

        track_type = URIRef(ONT + "Track")
        tracks = set(graph.subjects(RDF.type, track_type))
        part_of_unit = URIRef(ONT + "partOfUnit")
        belongs_to = URIRef(ONT + "belongsTo")
        source_page = URIRef(ONT + "sourcePage")

        missing_pu = sum(1 for t in tracks if not list(graph.objects(t, part_of_unit)))
        missing_bt = sum(1 for t in tracks if not list(graph.objects(t, belongs_to)))
        missing_sp = sum(1 for t in tracks if not list(graph.objects(t, source_page)))

        res = _run_shacl(graph)
        viol = res.get("violations") or []
        track_viol = [
            v for v in viol
            if str(v.get("focusNode", "")) in {str(t) for t in tracks}
        ]

        print(f"\n=== {store.name}")
        print(f"   nodes={len(nodes)} entities={len(entities)} triples={len(graph)}")
        print(f"   ex:Track instances in graph : {len(tracks)}")
        print(f"   Track missing partOfUnit    : {missing_pu}")
        print(f"   Track missing belongsTo     : {missing_bt}")
        print(f"   Track missing sourcePage    : {missing_sp}")
        print(f"   SHACL conforms={res.get('conforms')} "
              f"violations={res.get('violation_count')} (Track-related={len(track_viol)})")
        for v in track_viol[:8]:
            print(f"      - {v.get('focusNode')} | {v.get('resultPath')} | "
                  f"{v.get('sourceConstraintComponent')}")

        totals["tracks"] += len(tracks)
        totals["missing_pu"] += missing_pu
        totals["missing_bt"] += missing_bt
        totals["missing_sp"] += missing_sp
        totals["violations"] += int(res.get("violation_count") or 0)
        totals["track_violations"] += len(track_viol)
        all_violations.extend(track_viol)

    print("\n=== GRAND TOTAL ===")
    for k, v in totals.items():
        print(f"   {k:20s} {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
