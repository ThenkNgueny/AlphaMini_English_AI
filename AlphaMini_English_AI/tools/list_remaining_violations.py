#!/usr/bin/env python
"""Liệt kê 22 SHACL violation còn lại (không phải Track) sau PHASE 27.

Câu hỏi: các violation còn lại là **tiền tồn** (không do các fix của
PHASE 27 gây ra) hay là hậu quả của chúng?

In: focus node, path, constraint component, và shape đích.
Read-only, in-memory.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rdflib import RDF, URIRef  # noqa: E402

from src.kb.pipeline import _build_provenance, _run_shacl  # noqa: E402
from src.mapping.entity_extractor import extract_entities_with_stats  # noqa: E402
from src.mapping.linking import link  # noqa: E402
from src.mapping.triple_builder import build_triples  # noqa: E402
from src.structure.class_router import route_headings_with_stats  # noqa: E402
from src.structure.heading_detector import detect_headings_with_context  # noqa: E402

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
    kinds = Counter()
    detail = []
    for store in sorted(p for p in STORES.iterdir() if p.is_dir()):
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
        res = _run_shacl(graph)
        for v in res.get("violations") or []:
            focus = str(v.get("focusNode", ""))
            path = str(v.get("resultPath", ""))
            comp = str(v.get("sourceConstraintComponent", ""))
            # class của focus node
            cls = next(
                (str(o).rsplit("#", 1)[-1] for o in graph.objects(URIRef(focus), RDF.type)),
                "?",
            )
            kinds[(cls, path.rsplit("#", 1)[-1], comp.rsplit("#", 1)[-1])] += 1
            detail.append((store.name, cls, path.rsplit("#", 1)[-1], focus))

    print("=== violations theo (class, path, constraint) ===")
    for (cls, path, comp), n in kinds.most_common():
        print(f"   {n:4d}  {cls:22s} {path:28s} {comp}")

    print("\n=== mẫu focus node ===")
    seen = set()
    for store, cls, path, focus in detail:
        key = (cls, path)
        if key in seen:
            continue
        seen.add(key)
        print(f"   {store}  {cls}  {path}  {focus}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
