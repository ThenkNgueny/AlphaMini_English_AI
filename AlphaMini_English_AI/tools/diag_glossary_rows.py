#!/usr/bin/env python
"""Diagnose the visual-row grouping on the glossary table pages.

Prints, for every glossary page of the corpus:

* how many blocks the page holds;
* the distribution of the row sizes produced by
  :func:`src.ingestion.layout_regions.group_blocks_by_row`;
* for the first rows, the cell texts — so a broken grouping can be read
  directly instead of guessed.

Read-only: it only reads the Dataset.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.layout_regions import group_blocks_by_row  # noqa: E402


def _rect(b: dict):
    bbox = (b.get("layout") or {}).get("bbox") or []
    vals = []
    for v in bbox:
        try:
            vals.append(float(v))
        except (TypeError, ValueError):
            return None
    if len(vals) < 4:
        return None
    xs = vals[0::2]
    ys = vals[1::2]
    return (min(xs), min(ys), max(xs), max(ys))


def main() -> int:
    for ds in sorted((ROOT / "data" / "datasets").iterdir()):
        dj = ds / "dataset.json"
        if not dj.is_file():
            continue
        doc = json.loads(dj.read_text(encoding="utf-8"))
        for page in doc.get("pages", []):
            pno = int(page.get("page_number") or 0)
            blocks = list(page.get("blocks", []))
            if len(blocks) < 40:
                continue
            rows = group_blocks_by_row(blocks)
            sizes = collections.Counter(len(v) for v in rows.values())
            by_id = {b.get("block_id"): b for b in blocks}
            # Only pages that look like a glossary table: several columns
            # of short cells.
            if max(sizes) < 3:
                continue
            print(f"=== {ds.name} p{pno}: {len(blocks)} blocks, "
                  f"{len(rows)} row groups, sizes={dict(sizes)}")
            by_rows: dict[str, list[str]] = {}
            for bid, ids in rows.items():
                by_rows.setdefault(ids[0], ids)
            shown = 0
            for ids in list(by_rows.values())[:8]:
                cells = []
                for bid in ids:
                    b = by_id.get(bid, {})
                    t = (b.get("normalized_text") or "").strip()
                    r = _rect(b)
                    y = f"{r[1]:.0f}" if r else "?"
                    cells.append(f"[{y}]{t!r}")
                print("    " + " | ".join(cells))
                shown += 1
            if shown == 0:
                break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
