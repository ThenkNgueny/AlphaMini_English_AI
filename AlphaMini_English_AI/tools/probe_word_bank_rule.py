#!/usr/bin/env python
"""Measure a narrow *word bank* rule.

After PHASE 28 the row grouping is correct, so the word cards a page
prints **scattered** ("Find the words" activity) are rows of one cell
each.  Those cells were typed ``vocabulary`` before only by accident
(the broken grouping made every cell of the page a peer of every other
one).

The rule measured here is deliberately narrow:

* it only touches the cells the taxonomy would otherwise leave
  ``needs_review`` with the evidence ``single_token_no_zone``;
* the cell must be a single word of letters (not a number, not an
  option label, not a structural label);
* the page must hold at least :data:`MIN_BANK_CELLS` such cells — a
  page with one or two stray words is not a word bank.

The tool reports, for every threshold, how many cells the rule would
capture and what they are, so the rule is chosen from the data.

Read-only.  Usage::

    .venv/Scripts/python.exe tools/probe_word_bank_rule.py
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
from src.structure.heading_detector import detect_headings  # noqa: E402

RE_WORD = re.compile(r"^[A-Za-z][A-Za-z'’-]{1,20}$")
THRESHOLDS = (3, 5, 8, 12)


def _word_like(text: str) -> bool:
    stripped = (text or "").strip()
    if not RE_WORD.match(stripped):
        return False
    return not ct._CHOICE_LABEL.match(stripped)


def main() -> int:
    captured: dict[int, list[str]] = {t: [] for t in THRESHOLDS}
    per_source: dict[int, collections.Counter] = {
        t: collections.Counter() for t in THRESHOLDS
    }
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
            ambiguous = [
                record
                for record in typed
                if record.get("content_type") == "needs_review"
                and "single_token_no_zone" in (record.get("evidence") or [])
                and _word_like(record.get("normalized_text") or "")
            ]
            if not ambiguous:
                continue
            for threshold in THRESHOLDS:
                if len(ambiguous) < threshold:
                    continue
                for record in ambiguous:
                    captured[threshold].append(
                        f"{directory.name[-12:]} p{page_number} "
                        f"{(record.get('normalized_text') or '')!r}"
                    )
                per_source[threshold][directory.name[-12:]] += len(ambiguous)
    for threshold in THRESHOLDS:
        labels = captured[threshold]
        print(f"=== threshold {threshold} word-like cells on the page")
        print(f"  cells captured : {len(labels)}")
        for source, count in per_source[threshold].most_common():
            print(f"    {source}: {count}")
        print(f"  sample         : {labels[:25]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
