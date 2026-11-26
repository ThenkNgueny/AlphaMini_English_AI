"""Measure what the taxonomy does when the GLOSSARY heading is typed
correctly.

The heading detector has two paths that disagree about "GLOSSARY":

* ``SECTION_CANONICAL`` (exact match) returns the classification
  ``section``;
* ``structure_labels.match_structure_label`` returns ``glossary``.

The first one wins (it runs earlier), so the *vocabulary zone* of the
taxonomy never opens on the glossary pages: every headword there is
typed ``needs_review`` and never reaches the graph, while the
Vietnamese gloss next to it is published as a vocabulary item.

This script runs the real ``assign_regions`` twice — once with the
classification the detector produces today, once with the corrected
one — and prints the difference.  The point is to know what the fix
changes *before* changing it.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.content_taxonomy import assign_regions  # noqa: E402


def summarise(blocks: list[dict], heading_index: dict[str, str]) -> dict:
    classified = assign_regions(blocks, heading_index=heading_index)
    out = collections.Counter()
    for c in classified:
        out[c.get("content_type")] += 1
    return out


def main() -> int:
    dataset = ROOT / "data" / "datasets" / "ds-16c56ba97ee9c2a2" / "dataset.json"
    doc = json.loads(dataset.read_text(encoding="utf-8"))

    from src.structure.heading_detector import detect_headings

    pages = doc.get("pages", [])
    current_index: dict[str, str] = {}
    fixed_index: dict[str, str] = {}
    for page in pages:
        blocks = list(page.get("blocks", []))
        for ev in detect_headings(blocks):
            if not ev.block_id:
                continue
            current_index.setdefault(ev.block_id, ev.classification)
            # the corrected classification: the taxonomy's vocabulary
            # zone is opened by "glossary" / "wordlist"
            corrected = ev.classification
            if ev.raw_text.strip().upper() in ("GLOSSARY", "WORDLIST"):
                corrected = "glossary" if ev.raw_text.strip().upper() == "GLOSSARY" else "wordlist"
            fixed_index.setdefault(ev.block_id, corrected)

    changed = {
        k: (current_index[k], fixed_index[k])
        for k in current_index
        if current_index[k] != fixed_index[k]
    }
    print(f"=== headings whose classification changes: {len(changed)}")
    for k, (a, b) in list(changed.items())[:10]:
        print(f"    {a!r} -> {b!r}   ({k})")
    print()

    # run the taxonomy over the glossary pages with both indexes
    for label, index in (("CURRENT", current_index), ("FIXED", fixed_index)):
        total = collections.Counter()
        for page in pages:
            blocks = list(page.get("blocks", []))
            if not blocks:
                continue
            total.update(summarise(blocks, index))
        print(f"=== {label} taxonomy counts (whole dataset)")
        for k, v in total.most_common():
            print(f"    {k:20} {v}")
        print()

    # what happens on the glossary pages themselves?
    gloss_pages = [
        p for p in pages
        if any(
            (b.get("normalized_text") or "").strip().upper() == "GLOSSARY"
            for b in p.get("blocks", [])
        )
    ]
    print(f"=== glossary pages: {[p.get('page_number') for p in gloss_pages]}")
    for label, index in (("CURRENT", current_index), ("FIXED", fixed_index)):
        total = collections.Counter()
        for page in gloss_pages:
            total.update(summarise(list(page.get("blocks", [])), index))
        print(f"  {label}: {dict(total)}")
    print()

    # show the first glossary entries under both indexes
    if gloss_pages:
        page = gloss_pages[0]
        print("=== first 12 blocks of the glossary page, both indexes")
        cur = {c["block_id"]: c for c in assign_regions(list(page.get("blocks", [])), heading_index=current_index)}
        fix = {c["block_id"]: c for c in assign_regions(list(page.get("blocks", [])), heading_index=fixed_index)}
        for b in sorted(page.get("blocks", []), key=lambda x: x.get("reading_order") or 0)[:12]:
            bid = b.get("block_id")
            t = (b.get("normalized_text") or "")[:34]
            print(
                f"    {t!r:38} current={cur[bid].get('content_type'):16} "
                f"fixed={fix[bid].get('content_type')}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
