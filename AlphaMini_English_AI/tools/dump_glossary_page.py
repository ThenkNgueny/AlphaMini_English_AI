#!/usr/bin/env python
"""Dump the raw layout of the glossary pages so the fix can be designed.

Prints, per block of the glossary page: reading order, bbox, the text and
the content type the taxonomy assigns it today (with the heading index
the writer really uses).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.content_taxonomy import assign_regions  # noqa: E402
from src.structure.heading_detector import detect_headings  # noqa: E402


def main() -> int:
    dataset = ROOT / "data" / "datasets" / "ds-16c56ba97ee9c2a2" / "dataset.json"
    doc = json.loads(dataset.read_text(encoding="utf-8"))

    for page in doc.get("pages", []):
        blocks = list(page.get("blocks", []))
        texts = [(b.get("normalized_text") or "").strip() for b in blocks]
        if not any(t.upper() == "GLOSSARY" for t in texts):
            continue
        print(f"=== page {page.get('page_number')}  blocks={len(blocks)}")
        index: dict[str, str] = {}
        for ev in detect_headings(blocks):
            if ev.block_id:
                index.setdefault(ev.block_id, ev.classification)
        typed = {c["block_id"]: c for c in assign_regions(blocks, heading_index=index)}
        for b in sorted(blocks, key=lambda x: x.get("reading_order") or 0):
            bid = b.get("block_id")
            t = (b.get("normalized_text") or "").strip()
            bbox = b.get("bbox") or []
            c = typed.get(bid, {})
            print(
                f"  ro={b.get('reading_order'):>3} "
                f"bbox={bbox} "
                f"type={str(c.get('content_type')):16} "
                f"sub={str(c.get('content_subtype')):18} "
                f"text={t!r}"
            )
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
