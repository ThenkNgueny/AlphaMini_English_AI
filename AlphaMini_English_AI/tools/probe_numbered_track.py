#!/usr/bin/env python
"""Đo: có block "Track <số>" trong corpus không?

heading_detector.RE_TRACK = ``^\\s*Track\\s*$`` — chỉ khớp "Track" trần.
entity_extractor.RE_TRACK khớp cả "Track 7".

Hệ quả: block "Track 7" **không** bị heading detector tiêu thụ ⇒ đi qua
entity path ⇒ sinh instance ``ex:Track`` *không* có ``ex:belongsTo``
(TrackShape đòi minCount 1) ⇒ có thể vi phạm shape.

Câu hỏi đo: corpus có bao nhiêu block dạng đó, và chúng có tồn tại
trong 5 canonical store không?  Read-only.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

RE_NUMBERED_TRACK = re.compile(r"^\s*track\b[^a-z]*\d", re.IGNORECASE)
RE_ANY_TRACK = re.compile(r"^\s*track\b", re.IGNORECASE)
STORES = ROOT / "data" / "canonical"


def _blocks_of(store: Path) -> list[dict]:
    cj = store / "canonical.json"
    if cj.exists():
        data = json.loads(cj.read_text(encoding="utf-8"))
        blocks = data.get("blocks") if isinstance(data, dict) else None
        if blocks:
            return blocks
    bj = store / "blocks.jsonl"
    if bj.exists():
        return [
            json.loads(line)
            for line in bj.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    return []


def main() -> int:
    stores = sorted(p for p in STORES.iterdir() if p.is_dir()) if STORES.exists() else []
    if not stores:
        print("no canonical stores")
        return 0

    numbered = Counter()
    any_track = Counter()
    samples = []
    for store in stores:
        blocks = _blocks_of(store)
        for b in blocks:
            text = str(
                b.get("assembled_text")
                or b.get("normalized_text")
                or b.get("raw_text")
                or ""
            ).strip()
            if RE_ANY_TRACK.match(text):
                any_track[store.name] += 1
                if RE_NUMBERED_TRACK.match(text):
                    numbered[store.name] += 1
                    if len(samples) < 25:
                        samples.append(
                            (store.name, b.get("block_id"), b.get("content_type"), text)
                        )

    print("=== blocks whose text starts with 'Track' ===")
    for k, n in any_track.most_common():
        print(f"   {n:5d}  {k}")
    print(f"   TOTAL {sum(any_track.values())}")

    print("\n=== of those, the NUMBERED form ('Track 7') ===")
    for k, n in numbered.most_common():
        print(f"   {n:5d}  {k}")
    print(f"   TOTAL {sum(numbered.values())}")

    if samples:
        print("\n   samples:")
        for s, bid, ct, text in samples:
            print(f"     {s}  {bid}  ct={ct!r}  {text!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
