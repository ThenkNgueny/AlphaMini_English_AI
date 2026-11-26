#!/usr/bin/env python
"""Where does a label come from?  Report the taxonomy evidence of a label.

The tool runs the real taxonomy on the canonical blocks of every source
and prints, for the records whose text matches a label, the evidence
that typed them.

Read-only.  Usage::

    .venv/Scripts/python.exe tools/where_does_label_come_from.py is
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion import content_taxonomy as ct  # noqa: E402
from src.structure.heading_detector import detect_headings  # noqa: E402


def main() -> int:
    wanted = set(sys.argv[1:])
    hits: list[str] = []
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
            for record in typed:
                text = (record.get("normalized_text") or "").strip()
                if text not in wanted:
                    continue
                if record.get("content_type") != "vocabulary":
                    continue
                hits.append(
                    f"{directory.name[-12:]} p{page_number} "
                    f"{text!r} subtype={record.get('content_subtype')} "
                    f"evidence={record.get('evidence')}"
                )
    for line in hits:
        print(line)
    print(f"total vocabulary records with those labels: {len(hits)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
