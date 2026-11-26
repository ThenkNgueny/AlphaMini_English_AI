#!/usr/bin/env python
"""Counterfactual: how many English headwords does the closed vocabulary
zone cost the corpus?

The heading detector classifies the "GLOSSARY" / "WORDLIST" banner as
``section`` (the ``SECTION_CANONICAL`` table maps the banner onto a
canonical English name and the classification is ``section``), while the
taxonomy opens its *vocabulary zone* on the classifications
``wordlist`` / ``glossary`` / ``vocabulary``.  The zone therefore never
opens on a glossary page.

This script runs the real taxonomy twice per page — once with the
classification the detector produces today, once with the corrected one
— and reports, for every record whose type changes, whether the record
is a genuine English headword (a cell of the glossary table that sits
to the LEFT of the phonetic transcription) or something else (a unit
marker, a phonetic, a Vietnamese gloss).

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

from src.ingestion.content_taxonomy import assign_regions  # noqa: E402
from src.ingestion.layout_regions import group_blocks_by_row  # noqa: E402
from src.structure.heading_detector import detect_headings  # noqa: E402

RE_PHONETIC = re.compile(r"^[/\[].*[/\]]$")
RE_UNIT_MARKER = re.compile(r"^[Uu∪Ｕ]\s*\d{1,2}$")
RE_VI = re.compile(r"[àáảãạăâêôơưđÀÁẢÃẠĂÂÊÔƠƯĐ]")


def _rect(b: dict) -> tuple[float, float, float, float]:
    bb = (b.get("layout") or {}).get("bbox") or []
    if len(bb) != 8:
        return (0.0, 0.0, 0.0, 0.0)
    xs, ys = bb[0::2], bb[1::2]
    return (min(xs), min(ys), max(xs), max(ys))


def _corrected(ev) -> str:
    up = (ev.raw_text or "").strip().upper()
    if up == "GLOSSARY":
        return "glossary"
    if up == "WORDLIST":
        return "wordlist"
    return ev.classification


def main() -> int:
    kinds: Counter[str] = Counter()
    per_dataset: Counter[str] = Counter()
    samples: list[tuple[str, int, str, str, str]] = []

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
            cur_idx: dict[str, str] = {}
            fix_idx: dict[str, str] = {}
            for ev in detect_headings(blocks):
                if not ev.block_id:
                    continue
                cur_idx.setdefault(ev.block_id, ev.classification)
                fix_idx.setdefault(ev.block_id, _corrected(ev))
            if cur_idx == fix_idx:
                continue
            cur = {c["block_id"]: c for c in assign_regions(blocks, heading_index=cur_idx)}
            fix = {c["block_id"]: c for c in assign_regions(blocks, heading_index=fix_idx)}
            # the row of every block, so the column role can be decided
            rows = group_blocks_by_row(blocks)
            for bid, ids in rows.items():
                cells = [by_id[i] for i in ids if i in by_id]
                cells.sort(key=lambda b: _rect(b)[0])
                phon_idx = next(
                    (
                        i
                        for i, c in enumerate(cells)
                        if RE_PHONETIC.match((c.get("normalized_text") or "").strip())
                    ),
                    None,
                )
                for i, cell in enumerate(cells):
                    cb = cell.get("block_id")
                    if cb not in cur or cb not in fix:
                        continue
                    a = cur[cb].get("content_type")
                    b_ = fix[cb].get("content_type")
                    if a == b_:
                        continue
                    text = (cell.get("normalized_text") or "").strip()
                    if phon_idx is not None and i < phon_idx:
                        role = "headword"
                    elif phon_idx is not None and i == phon_idx:
                        role = "phonetic"
                    elif RE_UNIT_MARKER.match(text):
                        role = "unit_marker"
                    elif RE_VI.search(text):
                        role = "vietnamese"
                    else:
                        role = "other"
                    kinds[role] += 1
                    per_dataset[ds_dir.name] += 1
                    if role == "headword":
                        samples.append(
                            (ds_dir.name, page.get("page_number"), text, str(a), str(b_))
                        )

    print("=== records whose type changes when the zone opens, by column role")
    for k, v in kinds.most_common():
        print(f"    {k:<14} {v}")
    print()
    print("=== per dataset")
    for k, v in per_dataset.most_common():
        print(f"    {k:<24} {v}")
    print()
    print(f"=== recovered English headwords: {len(samples)}")
    for ds, pg, text, a, b_ in samples[:60]:
        print(f"    {ds} p{pg}  {text!r:24} {a} -> {b_}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
