#!/usr/bin/env python
"""Measure the glossary headwords on the **canonical** blocks.

The Dataset JSON stores the *result* of the taxonomy, so it cannot show
what the current code does.  The canonical store holds the raw OCR
blocks — the source of truth — so this tool runs the current taxonomy +
entity extraction on them and reports:

* how many headword cells the glossary table holds (the table layout is
  read with the *production* helper, so the measurement cannot drift
  away from the code it measures);
* how many of them the taxonomy types ``vocabulary``;
* how many reach the graph as an ``ex:VocabularyItem``;
* how many *non*-headword cells (transcription / gloss / unit marker) are
  published as vocabulary — those are the false positives.

Read-only: nothing is written, nothing is published.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.content_taxonomy import (  # noqa: E402
    assign_regions,
    vocabulary_table_layout,
)
from src.mapping.entity_extractor import extract_entities_with_stats  # noqa: E402
from src.structure.heading_detector import detect_headings  # noqa: E402

CANONICAL_ROOT = ROOT / "data" / "canonical"


def _text(b: dict) -> str:
    return (b.get("normalized_text") or b.get("raw_text") or "").strip()


def main() -> int:
    total_head = 0
    total_typed = 0
    total_published = 0
    total_junk = 0
    print("=== glossary tables (canonical blocks) ===")
    for d in sorted(CANONICAL_ROOT.iterdir()):
        path = d / "canonical.json"
        if not path.is_file():
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        for page in doc.get("pages") or []:
            blocks = list(page.get("blocks") or [])
            if len(blocks) < 10:
                continue
            layout = vocabulary_table_layout(blocks)
            if not layout:
                continue
            by_id = {str(b.get("block_id") or ""): b for b in blocks}
            head_cells = [
                by_id[bid]
                for bid, v in layout.items()
                if v["role"] == "headword" and bid in by_id
            ]
            index: dict[str, str] = {}
            for ev in detect_headings(blocks):
                if ev.block_id:
                    index.setdefault(ev.block_id, ev.classification)
            typed_blocks = []
            for c in assign_regions(blocks, heading_index=index):
                merged = dict(c)
                merged["content_type"] = c.get("content_type")
                typed_blocks.append(merged)
            typed = {c["block_id"]: c for c in typed_blocks}
            entities, _stats = extract_entities_with_stats(typed_blocks)
            published_labels = {e.label for e in entities if e.kind == "vocabulary"}

            typed_head = sum(
                1
                for b in head_cells
                if typed.get(b.get("block_id"), {}).get("content_type")
                in ("vocabulary", "phrase")
            )
            published_head = sum(1 for b in head_cells if _text(b) in published_labels)
            head_texts = {_text(b) for b in head_cells}
            junk = sum(
                1
                for b in blocks
                if _text(b)
                and _text(b) not in head_texts
                and _text(b) in published_labels
            )
            total_head += len(head_cells)
            total_typed += typed_head
            total_published += published_head
            total_junk += junk
            print(
                f"  {d.name} p{page.get('page_number')}: "
                f"headwords={len(head_cells)} typed={typed_head} "
                f"published={published_head} non-headword-published={junk}"
            )
    print()
    print(f"headwords in the glossary tables  : {total_head}")
    print(f"typed as vocabulary by the taxonomy: {total_typed}")
    print(f"published as ex:VocabularyItem     : {total_published}")
    print(f"non-headword cells published too   : {total_junk}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
