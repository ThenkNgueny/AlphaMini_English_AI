#!/usr/bin/env python
"""Print the headings and the content types around the glossary pages.

Shows what the *next* heading after the glossary is (so the vocabulary
zone cannot leak) and which pages follow the glossary table.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.structure.heading_detector import detect_headings  # noqa: E402


def main() -> int:
    dataset = ROOT / "data" / "datasets" / "ds-16c56ba97ee9c2a2" / "dataset.json"
    doc = json.loads(dataset.read_text(encoding="utf-8"))
    for page in doc.get("pages", []):
        pno = page.get("page_number")
        blocks = list(page.get("blocks", []))
        if not (70 <= int(pno or 0) <= 85):
            continue
        heads = []
        for ev in detect_headings(blocks):
            heads.append(
                f"      HEADING ro={ev.reading_order:>3} class={ev.classification:<12} "
                f"key={ev.stable_key:<28} text={ev.raw_text!r}"
            )
        types = Counter(b.get("content_type") for b in blocks)
        print(f"=== page {pno}  blocks={len(blocks)}")
        for h in heads:
            print(h)
        print(f"      types: {dict(types)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
