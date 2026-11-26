#!/usr/bin/env python
"""Counterfactual cấp graph cho Fix #1 (heading-consumed suppression).

Chạy pipeline thật trên từng canonical store hai lần:

  A. **CÓ** suppression (source hiện tại) — block đã bị heading detector
     tiêu thụ không được publish lần thứ hai.
  B. **KHÔNG** suppression (counterfactual) — mọi block đều được offer
     cho extractor, kể cả block đã là heading.

So sánh: số triple, số SHACL violation, số instance ``ex:Track``,
số URI bị **mâu thuẫn** (cùng một URI nhưng ``ex:labelEn`` khác nhau —
dấu hiệu "một source block, hai identity, bản yếu thắng").

Read-only — không sửa source, không ghi file.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rdflib import RDF, URIRef  # noqa: E402

from src.structure.heading_detector import detect_headings_with_context  # noqa: E402
from src.structure.class_router import route_headings_with_stats  # noqa: E402
from src.mapping import entity_extractor as ee  # noqa: E402
from src.mapping.linking import link  # noqa: E402
from src.mapping.triple_builder import build_triples  # noqa: E402
from src.kb.pipeline import _build_provenance, _run_shacl  # noqa: E402

ONT = "https://alphamini.edu.vn/ontology#"
STORES = ROOT / "data" / "canonical"
TRACK = URIRef(ONT + "Track")
LABEL_EN = URIRef(ONT + "labelEn")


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


def _run(blocks, store_name):
    events, unit_context = detect_headings_with_context(blocks)
    pages = sorted({int(b.get("page_number", 0) or 0) for b in blocks})
    nodes, route_stats = route_headings_with_stats(
        events, unit_context=unit_context, pages=pages, total_pages=len(pages)
    )
    entities, stats = ee.extract_entities_with_stats(blocks)
    nodes, entities = link(nodes, entities, unit_context)
    provenance = _build_provenance(blocks, store_name, pdf_filename=None)
    graph = build_triples(
        nodes,
        entities,
        provenance=provenance,
        placement=route_stats.get("placement") or {},
    )
    graph += provenance.graph
    return graph, stats, nodes, entities


def _contradictions(graph) -> int:
    """URI nào mang >1 giá trị ``ex:labelEn`` khác nhau."""
    n = 0
    for subj in set(graph.subjects(LABEL_EN, None)):
        vals = {str(o) for o in graph.objects(subj, LABEL_EN)}
        if len(vals) > 1:
            n += 1
    return n


def main() -> int:
    stores = sorted(p for p in STORES.iterdir() if p.is_dir()) if STORES.exists() else []
    if not stores:
        print("no canonical stores")
        return 0

    real_detect = ee.detect_headings if hasattr(ee, "detect_headings") else None
    # ``extract_entities_with_stats`` imports detect_headings *inside* the
    # function, so patching the module attribute is enough.
    import src.structure.heading_detector as hd

    orig = hd.detect_headings
    totals = {"A_triples": 0, "B_triples": 0, "A_viol": 0, "B_viol": 0,
              "A_track": 0, "B_track": 0, "A_contra": 0, "B_contra": 0,
              "A_ent": 0, "B_ent": 0}

    for store in stores:
        blocks = _blocks_of(store)
        if not blocks:
            continue

        # A — có suppression (source hiện tại)
        gA, sA, nA, eA = _run(blocks, store.name)

        # B — không suppression: heading detector trả về rỗng ⇒
        # consumed_block_ids rỗng ⇒ mọi block được offer cho extractor.
        hd.detect_headings = lambda _blocks: []
        try:
            gB, sB, nB, eB = _run(blocks, store.name)
        finally:
            hd.detect_headings = orig

        rA, rB = _run_shacl(gA), _run_shacl(gB)
        tA = len(set(gA.subjects(RDF.type, TRACK)))
        tB = len(set(gB.subjects(RDF.type, TRACK)))

        print(f"\n=== {store.name}")
        print(f"   A (có suppression) : triples={len(gA):6d} entities={len(eA):4d} "
              f"Track={tA:4d} violations={rA.get('violation_count')} "
              f"contradictions={_contradictions(gA)}")
        print(f"   B (không suppress) : triples={len(gB):6d} entities={len(eB):4d} "
              f"Track={tB:4d} violations={rB.get('violation_count')} "
              f"contradictions={_contradictions(gB)}")
        by_kind_B = sB.get("by_kind", {})
        print(f"   B by_kind           : {by_kind_B}")
        if sB.get("skip_reasons", {}).get("consumed_by_heading"):
            print(f"   B still suppressed  : {sB['skip_reasons']['consumed_by_heading']}")

        totals["A_triples"] += len(gA)
        totals["B_triples"] += len(gB)
        totals["A_viol"] += int(rA.get("violation_count") or 0)
        totals["B_viol"] += int(rB.get("violation_count") or 0)
        totals["A_track"] += tA
        totals["B_track"] += tB
        totals["A_contra"] += _contradictions(gA)
        totals["B_contra"] += _contradictions(gB)
        totals["A_ent"] += len(eA)
        totals["B_ent"] += len(eB)

    print("\n=== GRAND TOTAL ===")
    for k, v in totals.items():
        print(f"   {k:12s} {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
