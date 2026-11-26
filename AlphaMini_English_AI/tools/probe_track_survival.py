#!/usr/bin/env python
"""Kiểm tra: sau khi entity extractor bỏ qua block đã bị heading tiêu thụ,
các Track vẫn còn trong graph (qua class_router) hay đã mất?

Chạy trên mọi canonical store trên đĩa và in:
  * node theo classification (sau orphan drop)
  * entity theo kind
  * track node còn sống hay không
"""
from __future__ import annotations

import sys
from collections import Counter

sys.path.insert(0, ".")

from src.structure.heading_detector import detect_headings
from src.structure.class_router import route_headings
from src.mapping.entity_extractor import extract_entities_with_stats
from tests.canonical_fixtures import canonical_blocks, canonical_stores


def main() -> int:
    total_nodes = Counter()
    total_ents = Counter()
    stores = 0
    track_total = 0
    for d in canonical_stores():
        blocks = canonical_blocks(d)
        if not blocks:
            continue
        stores += 1
        headings = detect_headings(blocks)
        nodes = route_headings(headings)
        for n in nodes:
            total_nodes[n.classification] += 1
        entities, stats = extract_entities_with_stats(blocks)
        for e in entities:
            total_ents[e.kind] += 1
        tracks = [n for n in nodes if n.classification == "track"]
        track_total += len(tracks)
        print(f"{d.name}: blocks={len(blocks)} headings={len(headings)} "
              f"nodes={len(nodes)} tracks={len(tracks)} entities={len(entities)} "
              f"skip={stats['skipped']}")
        print(f"    skip_reasons={dict(sorted(stats['skip_reasons'].items(), key=lambda kv: -kv[1])[:8])}")

    print()
    print(f"stores={stores} track_nodes_total={track_total}")
    print("nodes:", dict(sorted(total_nodes.items(), key=lambda kv: -kv[1])))
    print("entities:", dict(sorted(total_ents.items(), key=lambda kv: -kv[1])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
