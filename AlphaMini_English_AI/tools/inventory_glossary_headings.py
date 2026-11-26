#!/usr/bin/env python
"""Inventory of every GLOSSARY / WORDLIST heading the corpus holds.

Prints, per Dataset: the raw text, the classification the detector
gives it, the stable key and the unit scope it gets.  The point is to
see whether the *exact* path ("GLOSSARY") and the *tolerated* path
("Glosary") produce the **same** classification and the **same**
instance key — they must, or the same physical section lands in the
graph twice under two identities.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.structure.heading_detector import detect_headings  # noqa: E402


def main() -> int:
    datasets = sorted((ROOT / "data" / "datasets").glob("*/dataset.json"))
    if not datasets:
        print("no dataset.json found")
        return 2

    grand: dict[str, int] = {}
    for path in datasets:
        doc = json.loads(path.read_text(encoding="utf-8"))
        blocks = [
            dict(b, page_number=p.get("page_number"))
            for p in doc.get("pages", [])
            for b in p.get("blocks", [])
        ]
        events = detect_headings(blocks)
        hits = [
            e
            for e in events
            if "gloss" in e.raw_text.lower()
            or "wordlist" in e.raw_text.lower()
            or e.classification in ("glossary", "wordlist")
        ]
        print(f"=== {path.parent.name}  headings={len(events)}  hits={len(hits)}")
        for e in hits:
            print(
                f"    page={e.page_number:<4} ro={e.reading_order:<4} "
                f"raw={e.raw_text!r:22} class={e.classification!r:14} "
                f"key={e.stable_key!r:32} label_en={e.canonical_label_en!r}"
            )
            grand[e.classification] = grand.get(e.classification, 0) + 1
    print()
    print(f"=== classification totals: {grand}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
