#!/usr/bin/env python
"""Ground truth of the glossary tables: which English headwords exist,
and which of them the published graph actually carries.

A glossary entry row is a visual row that holds a **phonetic
transcription** (``/bæg/``).  Inside such a row the columns are:

    | EN headword | phonetic | VI gloss | unit marker |

The headword is the leftmost cell of the row.  The script collects the
headword of every glossary row of every Dataset, de-duplicates it and
prints the list, so the *expected* vocabulary set of the corpus is a
measurement rather than an assumption.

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
    xs, ys = bb[0::2], bb[1::2]
    return (min(xs), min(ys), max(xs), max(ys))


def _rows_of(blocks: list[dict]) -> list[list[dict]]:
    """The distinct visual rows of a page (no duplicated row listing)."""
    by_id = {b.get("block_id"): b for b in blocks if b.get("block_id")}
    index = group_blocks_by_row(blocks)
    seen: set[tuple[str, ...]] = set()
    rows: list[list[dict]] = []
    for ids in index.values():
        key = tuple(ids)
        if key in seen:
            continue
        seen.add(key)
        rows.append(sorted((by_id[i] for i in ids if i in by_id), key=lambda b: _rect(b)[0]))
    return rows


def main() -> int:
    summary: Counter[str] = Counter()
    all_headwords: dict[str, set[str]] = {}
    for ds_dir in sorted((ROOT / "data" / "datasets").iterdir()):
        path = ds_dir / "dataset.json"
        if not path.exists():
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        headwords: set[str] = set()
        rows_total = 0
        for page in doc.get("pages", []):
            blocks = list(page.get("blocks", []))
            if not blocks:
                continue
            for cells in _rows_of(blocks):
                texts = [(c.get("normalized_text") or "").strip() for c in cells]
                if not any(RE_PHONETIC.match(t) for t in texts):
                    continue
                # the headword is the leftmost cell that is neither a
                # phonetic nor a unit marker
                head = ""
                for cell, text in zip(cells, texts):
                    if not text or RE_PHONETIC.match(text) or RE_UNIT_MARKER.match(text):
                        continue
                    head = text
                    break
                if not head:
                    continue
                rows_total += 1
                headwords.add(head)
        if not headwords:
            continue
        all_headwords[ds_dir.name] = headwords
        summary[ds_dir.name] = rows_total
        print(f"=== {ds_dir.name}: glossary rows={rows_total} unique headwords={len(headwords)}")
        print(f"    {sorted(headwords)}")
        print()
    print("=== rows per dataset:", dict(summary))
    print(f"=== unique headwords over the corpus: {sum(len(v) for v in all_headwords.values())}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
