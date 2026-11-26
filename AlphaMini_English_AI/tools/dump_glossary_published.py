#!/usr/bin/env python
"""Show which glossary cells the current code publishes as vocabulary.

Read-only diagnostic for PHASE 28.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.content_taxonomy import assign_regions  # noqa: E402
from src.mapping.entity_extractor import extract_entities_with_stats  # noqa: E402
from src.structure.heading_detector import detect_headings  # noqa: E402

CANON = ROOT / "data" / "canonical" / "s-16c56ba97ee9c2a2602a50f793865a0e" / "canonical.json"


def main() -> int:
    doc = json.loads(CANON.read_text(encoding="utf-8"))
    for page in doc.get("pages") or []:
        pno = int(page.get("page_number") or 0)
        if pno not in (74, 75):
            continue
        blocks = list(page.get("blocks") or [])
        index: dict[str, str] = {}
        for ev in detect_headings(blocks):
            if ev.block_id:
                index.setdefault(ev.block_id, ev.classification)
        typed_blocks = []
        for c in assign_regions(blocks, heading_index=index):
            merged = dict(c)
            merged["content_type"] = c.get("content_type")
            typed_blocks.append(merged)
        entities, _ = extract_entities_with_stats(typed_blocks)
        print(f"=== page {pno}: {len(entities)} vocabulary entities")
        seen = set()
        for e in entities:
            if e.kind != "vocabulary":
                continue
            key = (e.label, e.label_alt)
            if key in seen:
                continue
            seen.add(key)
            print(
                f"    label={e.label!r:28} alt={e.label_alt!r:24} "
                f"src={e.source_text[:40]!r}"
            )
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
