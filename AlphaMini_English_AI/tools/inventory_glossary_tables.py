#!/usr/bin/env python
"""Inventory the *glossary tables* of the whole corpus, geometrically.

A glossary entry row is a row that carries a **phonetic transcription**
(``/bæg/``) — that is what makes it a glossary row and not an ordinary
table of the book.  The script groups the blocks of every page into
rows and reports, for every row that holds a phonetic cell:

* the cell to the LEFT of the phonetic  -> candidate headword
* the cell to the RIGHT                  -> candidate gloss
* every cell                            -> its x position

Read-only.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.layout_regions import group_blocks_by_row  # noqa: E402

RE_PHONETIC = re.compile(r"^[/\[].*[/\]]$")
RE_UNIT_MARKER = re.compile(r"^[Uu∪Ｕ]\s*\d{1,2}$")


def _rect(b: dict) -> tuple[float, float, float, float]:
    bb = (b.get("layout") or {}).get("bbox") or []
    if len(bb) != 8:
        return (0.0, 0.0, 0.0, 0.0)
    xs = bb[0::2]
    ys = bb[1::2]
    return (min(xs), min(ys), max(xs), max(ys))


def main() -> int:
    grand = Counter()
    for ds_dir in sorted((ROOT / "data" / "datasets").iterdir()):
        path = ds_dir / "dataset.json"
        if not path.exists():
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        for page in doc.get("pages", []):
            blocks = list(page.get("blocks", []))
            if not blocks:
                continue
            by_id = {b.get("block_id"): b for b in blocks}
            rows = group_blocks_by_row(blocks)
            gloss_rows = []
            for row_ids in rows.values():
                cells = [by_id[i] for i in row_ids if i in by_id]
                cells.sort(key=lambda b: _rect(b)[0])
                if not any(
                    RE_PHONETIC.match((c.get("normalized_text") or "").strip())
                    for c in cells
                ):
                    continue
                gloss_rows.append(cells)
            if not gloss_rows:
                continue
            print(
                f"=== {ds_dir.name} page {page.get('page_number')}: "
                f"glossary rows={len(gloss_rows)}"
            )
            for cells in gloss_rows[:6]:
                parts = []
                for c in cells:
                    t = (c.get("normalized_text") or "").strip()
                    role = (
                        "PHON"
                        if RE_PHONETIC.match(t)
                        else "UNIT"
                        if RE_UNIT_MARKER.match(t)
                        else "text"
                    )
                    parts.append(f"{role}@{int(_rect(c)[0])}:{t!r}")
                print("    " + " | ".join(parts))
            # roles of the cell left / right of the phonetic
            left_kinds: Counter[str] = Counter()
            right_kinds: Counter[str] = Counter()
            for cells in gloss_rows:
                idx = next(
                    (
                        i
                        for i, c in enumerate(cells)
                        if RE_PHONETIC.match((c.get("normalized_text") or "").strip())
                    ),
                    None,
                )
                if idx is None:
                    continue
                if idx > 0:
                    left = cells[idx - 1]
                    left_kinds[left.get("content_type")] += 1
                if idx + 1 < len(cells):
                    right = cells[idx + 1]
                    right_kinds[right.get("content_type")] += 1
            print(f"    left-of-phonetic types : {dict(left_kinds)}")
            print(f"    right-of-phonetic types: {dict(right_kinds)}")
            grand.update(left_kinds)
            grand.update(right_kinds)
    print()
    print("=== totals (left+right of phonetic):", dict(grand))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
