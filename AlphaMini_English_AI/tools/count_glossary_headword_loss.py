#!/usr/bin/env python
"""How many glossary headwords does the Dataset type as ``vocabulary``?

The glossary table of the corpus is read **geometrically**: the cells
are clustered into columns (by x) and rows (by y), and the leftmost
English column of an entry row is the headword.

This tool reports, per glossary page, how many headwords the Dataset
types as ``vocabulary`` today — the number the fix has to move.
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


def _rect(b: dict) -> tuple[float, float, float, float] | None:
    bb = b.get("layout", {}).get("bbox") or b.get("bbox") or []
    try:
        vals = [float(v) for v in bb]
    except (TypeError, ValueError):
        return None
    if len(vals) < 4:
        return None
    xs, ys = vals[0::2], vals[1::2]
    return (min(xs), min(ys), max(xs), max(ys))


def _text(b: dict) -> str:
    return (b.get("normalized_text") or b.get("raw_text") or "").strip()


def main() -> int:
    total_head = 0
    total_vocab = 0
    for ds_dir in sorted((ROOT / "data" / "datasets").iterdir()):
        path = ds_dir / "dataset.json"
        if not path.exists():
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        for page in doc.get("pages", []):
            blocks = list(page.get("blocks", []))
            if not blocks:
                continue
            rows = group_blocks_by_row(blocks)
            by_id = {b.get("block_id"): b for b in blocks}
            # a glossary row = a row that holds a phonetic transcription
            gloss_rows = []
            for ids in {tuple(v) for v in rows.values()}:
                cells = [by_id[i] for i in ids if i in by_id]
                if any(RE_PHONETIC.match(_text(c)) for c in cells):
                    gloss_rows.append(sorted(cells, key=lambda c: _rect(c)[0]))
            if len(gloss_rows) < 5:
                continue
            head = [row[0] for row in gloss_rows]
            types = Counter(str(b.get("content_type")) for b in head)
            vocab = types.get("vocabulary", 0)
            total_head += len(head)
            total_vocab += vocab
            print(
                f"=== {ds_dir.name} page {page.get('page_number')}: "
                f"glossary rows={len(gloss_rows)} headwords typed vocabulary={vocab}"
            )
            print(f"    headword types: {dict(types)}")
            missing = [_text(b) for b in head if str(b.get("content_type")) != "vocabulary"]
            print(f"    not vocabulary ({len(missing)}): {missing[:40]}")
    print()
    print(f"=== glossary headwords in the corpus: {total_head}")
    print(f"=== typed as vocabulary today        : {total_vocab}")
    print(f"=== NOT typed as vocabulary (lost)   : {total_head - total_vocab}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
