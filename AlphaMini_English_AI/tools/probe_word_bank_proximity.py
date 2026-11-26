#!/usr/bin/env python
"""Measure a *word bank* rule by proximity, not by row.

PHASE 28 fixed the row grouping.  The rows of a page that prints
scattered word cards (the "Find the words" activity) are rows of
**one** cell each, so those cards lost the accidental vocabulary typing
they had while the grouping was broken.

A word bank is a **cluster** of word-like cells: several single-word
cells that stand close to each other on the page.  The tool measures
how many cells a proximity rule would capture, for a few radii, so the
rule is chosen from the data and not from a guess.

Read-only.  Usage::

    .venv/Scripts/python.exe tools/probe_word_bank_proximity.py
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion import content_taxonomy as ct  # noqa: E402
from src.ingestion.layout_regions import block_rect  # noqa: E402
from src.structure.heading_detector import detect_headings  # noqa: E402

RE_WORD = re.compile(r"^[A-Za-z][A-Za-z'’-]{1,20}$")
RADII = (400, 600, 800, 1200, 2000)


def _word_like(text: str) -> bool:
    stripped = (text or "").strip()
    if not RE_WORD.match(stripped):
        return False
    return not ct._CHOICE_LABEL.match(stripped)


def _centre(block: dict) -> tuple[float, float] | None:
    rect = block_rect(block)
    if rect is None:
        return None
    return ((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2)


def main() -> int:
    captured: dict[int, set[str]] = {r: set() for r in RADII}
    banks: dict[int, int] = {r: 0 for r in RADII}
    per_source: dict[int, collections.Counter] = {r: collections.Counter() for r in RADII}
    pages_with = {r: 0 for r in RADII}

    for directory in sorted((ROOT / "data" / "canonical").iterdir()):
        canonical = directory / "canonical.json"
        if not canonical.is_file():
            continue
        payload = json.loads(canonical.read_text(encoding="utf-8"))
        by_page: dict[int, list[dict]] = collections.defaultdict(list)
        for block in payload.get("blocks") or []:
            by_page[int(block.get("page_number") or 0)].append(block)
        for page_number, blocks in sorted(by_page.items()):
            if not blocks:
                continue
            index = {}
            for ev in detect_headings(blocks):
                if ev.block_id:
                    index.setdefault(ev.block_id, ev.classification)
            typed = ct.assign_regions(blocks, heading_index=index)
            words = []
            for record in typed:
                if not _word_like(record.get("normalized_text") or ""):
                    continue
                centre = _centre(record)
                if centre is None:
                    continue
                words.append((str(record.get("block_id")), centre))
            if len(words) < 3:
                continue
            for radius in RADII:
                # A cluster: a cell and at least two others within the
                # radius of each other.
                cluster: set[str] = set()
                for i, (bid_i, centre_i) in enumerate(words):
                    near = [
                        bid_j
                        for j, (bid_j, centre_j) in enumerate(words)
                        if i != j
                        and (
                            (centre_i[0] - centre_j[0]) ** 2
                            + (centre_i[1] - centre_j[1]) ** 2
                        )
                        <= radius * radius
                    ]
                    if len(near) >= 2:
                        cluster.add(bid_i)
                        cluster.update(near)
                if not cluster:
                    continue
                banks[radius] += 1
                pages_with[radius] += 1
                captured[radius].update(
                    f"{directory.name}:{bid}" for bid in cluster
                )
                per_source[radius][directory.name[-12:]] += len(cluster)

    for radius in RADII:
        print(f"=== radius {radius} px")
        print(f"  clusters             : {banks[radius]}")
        print(f"  pages with a cluster : {pages_with[radius]}")
        print(f"  cells captured       : {len(captured[radius])}")
        for source, count in per_source[radius].most_common():
            print(f"    {source}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
