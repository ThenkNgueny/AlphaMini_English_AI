#!/usr/bin/env python
"""Where did a vocabulary label go?  Trace one label through the pipeline.

The tool finds the records whose text matches a label, prints how the
taxonomy types them (before and after the PHASE 28 fixes) and shows the
row peers of the record.

Read-only.  Usage::

    .venv/Scripts/python.exe tools/trace_vocabulary_label.py "play football"
"""
from __future__ import annotations

import collections
import contextlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion import content_taxonomy as ct  # noqa: E402
from src.ingestion import layout_regions as lr  # noqa: E402
from src.ingestion.dataset_writer import _serialize_page_blocks  # noqa: E402
from src.mapping import entity_extractor as ee  # noqa: E402
from src.structure.heading_detector import detect_headings  # noqa: E402


def _canonical_pages() -> list[tuple[str, int, list[dict]]]:
    out: list[tuple[str, int, list[dict]]] = []
    root = ROOT / "data" / "canonical"
    for directory in sorted(root.iterdir()):
        canonical = directory / "canonical.json"
        if not canonical.is_file():
            continue
        payload = json.loads(canonical.read_text(encoding="utf-8"))
        blocks_by_page: dict[int, list[dict]] = collections.defaultdict(list)
        for block in payload.get("blocks") or []:
            page = block.get("page_number")
            if page is None:
                continue
            blocks_by_page[int(page)].append(block)
        for page in payload.get("pages") or []:
            number = int(page.get("page_number") or 0)
            out.append(
                (directory.name, number, blocks_by_page.get(number, []))
            )
    return out


def main() -> int:
    label = sys.argv[1] if len(sys.argv) > 1 else "play football"
    for source, page_number, blocks in _canonical_pages():
        if not blocks:
            continue
        hits = [
            b
            for b in blocks
            if (b.get("normalized_text") or "").strip() == label
        ]
        if not hits:
            continue
        print(f"=== {source} p{page_number}: {len(hits)} record(s) == {label!r}")
        serialized = _serialize_page_blocks(page_number, blocks)
        index = {}
        for ev in detect_headings(blocks):
            if ev.block_id:
                index.setdefault(ev.block_id, ev.classification)
        typed = {
            c["block_id"]: c
            for c in ct.assign_regions(blocks, heading_index=index)
        }
        rows = lr.group_blocks_by_row(blocks)
        by_id = {str(b.get("block_id")): b for b in blocks}
        for hit in hits:
            bid = str(hit.get("block_id"))
            record = next(
                (r for r in serialized if r.get("block_id") == bid), {}
            )
            classification = typed.get(bid, {})
            row = rows.get(bid, [])
            print(f"  block {bid}")
            print(f"    taxonomy type    : {classification.get('content_type')}")
            print(f"    evidence         : {classification.get('evidence')}")
            print(f"    needs_review     : {classification.get('needs_review')}")
            print(f"    dataset type     : {record.get('content_type')}")
            print(f"    dataset subtype  : {record.get('content_subtype')}")
            print(f"    assembled        : {record.get('assembled_text')!r}")
            print(f"    source_block_ids : {record.get('source_block_ids')}")
            print(f"    row peers        : {len(row)}")
            for peer in row:
                peer_block = by_id.get(peer, {})
                peer_typed = typed.get(peer, {})
                print(
                    f"       {peer!r:>28} type={peer_typed.get('content_type')}"
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
