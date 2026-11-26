#!/usr/bin/env python
"""PHASE 32 — probe cấu trúc scope (lesson/unit) của vocabulary vs example.

Kiểm tra: cùng trang vs cùng related_node_uri vs trang lệch, và hướng
(vocab trước example hay ngược lại).
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.mapping.entity_extractor import extract_entities  # noqa: E402
from src.mapping.relation_extractor import (  # noqa: E402
    EXAMPLE_KINDS,
    _is_sentence,
    _mentions,
)

OUT = ROOT / "Test" / "phase32" / "evidence"
OUT.mkdir(parents=True, exist_ok=True)


def main() -> int:
    lines: list[str] = []
    stats: collections.Counter[str] = collections.Counter()
    rows: list[dict] = []

    for directory in sorted((ROOT / "data" / "datasets").iterdir()):
        if not (directory / "dataset.json").is_file():
            continue
        _meta, blocks, _ = load_dataset(directory)
        entities = extract_entities(blocks)
        vocabs = [e for e in entities if e.kind == "vocabulary"]
        cands = [e for e in entities if e.kind in EXAMPLE_KINDS and _is_sentence(e.label)]

        # index example theo related_node_uri
        by_scope: dict[str, list] = collections.defaultdict(list)
        for c in cands:
            if c.related_node_uri:
                by_scope[c.related_node_uri].append(c)

        for v in vocabs:
            stats["vocab"] += 1
            if not v.related_node_uri:
                stats["vocab_no_scope"] += 1
            scope = v.related_node_uri
            scoped = by_scope.get(scope, []) if scope else []
            hit_scope = None
            for c in scoped:
                if _mentions(c.label, v.label):
                    hit_scope = c
                    break
            if hit_scope is not None:
                stats["scope_hit"] += 1
                delta = hit_scope.page_number - v.page_number
                stats[f"scope_delta_{delta:+d}" if -3 <= delta <= 3 else "scope_delta_other"] += 1
                if delta < 0:
                    stats["scope_hit_backward"] += 1
                rows.append(
                    {
                        "vocab": v.label,
                        "vocab_page": v.page_number,
                        "scope": (scope or "").split("#")[-1],
                        "example": hit_scope.label,
                        "example_page": hit_scope.page_number,
                        "example_kind": hit_scope.kind,
                        "delta": delta,
                    }
                )
            else:
                stats["scope_miss"] += 1

    print("=== scope probe ===")
    for k, v in sorted(stats.items()):
        print(f"  {k:26} {v}")
    print()
    print("=== mẫu scope hit (20) ===")
    for r in rows[:20]:
        print("  " + json.dumps(r, ensure_ascii=False))
    print()
    print("=== scope hit backward (mẫu) ===")
    back = [r for r in rows if r["delta"] < 0][:12]
    for r in back:
        print("  " + json.dumps(r, ensure_ascii=False))

    (OUT / "m05_scope_probe.json").write_text(
        json.dumps({"stats": dict(stats), "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\nwritten {OUT / 'm05_scope_probe.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
