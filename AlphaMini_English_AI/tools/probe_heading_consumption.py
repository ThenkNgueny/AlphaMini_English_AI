#!/usr/bin/env python
"""Đo mức độ "consumed_by_heading" nuốt oan vocabulary thật.

Câu hỏi: sau Fix #1 (bỏ block đã bị heading detector tiêu thụ khỏi
vocabulary extraction), có bao nhiêu block thực sự là *vocabulary* bị mất?

Đo trên mọi canonical store trên đĩa:
  * content_type của các block bị heading consume
  * text của chúng (mẫu 30 dòng)
  * đối chiếu: trong số đó có block nào *trước đây* thực sự sinh ra
    VocabularyItem không (nếu có → Fix #1 quá rộng).
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.structure.heading_detector import detect_headings  # noqa: E402
from src.mapping.entity_extractor import extract_entities_with_stats  # noqa: E402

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
        return [json.loads(line) for line in bj.read_text(encoding="utf-8").splitlines() if line.strip()]
    return []


def main() -> int:
    stores = sorted(p for p in STORES.iterdir() if p.is_dir()) if STORES.exists() else []
    if not stores:
        print("no canonical stores found")
        return 0

    grand = Counter()
    for store in stores:
        blocks = _blocks_of(store)
        if not blocks:
            continue
        headings = detect_headings(blocks)
        consumed = {
            str(getattr(ev, "block_id", "")).split("/frag", 1)[0]
            for ev in headings
            if getattr(ev, "block_id", "")
        }
        if not consumed:
            continue
        by_id = {str(b.get("block_id") or ""): b for b in blocks}
        ctypes = Counter()
        samples = []
        for bid in consumed:
            b = by_id.get(bid)
            if b is None:
                continue
            ct = str(b.get("content_type") or "<none>")
            ctypes[ct] += 1
            if len(samples) < 30:
                txt = (b.get("normalized_text") or b.get("raw_text") or "")[:70]
                samples.append(f"      [{ct}] {txt!r}")
        print(f"\n=== {store.name}: {len(blocks)} blocks, {len(headings)} headings, {len(consumed)} consumed")
        print("   consumed by content_type:")
        for ct, n in ctypes.most_common():
            print(f"      {n:5d}  {ct}")
        print("   samples:")
        for s in samples:
            print(s)
        grand.update(ctypes)

    print("\n=== GRAND TOTAL consumed-by-heading, by content_type ===")
    for ct, n in grand.most_common():
        print(f"   {n:6d}  {ct}")

    # Đối chiếu: block bị consume nhưng vẫn sinh được vocabulary entity?
    print("\n=== Cross-check: consumed blocks that still yield a vocabulary entity ===")
    total_regressed = 0
    for store in stores:
        blocks = _blocks_of(store)
        if not blocks:
            continue
        headings = detect_headings(blocks)
        consumed = {
            str(getattr(ev, "block_id", "")).split("/frag", 1)[0]
            for ev in headings
            if getattr(ev, "block_id", "")
        }
        if not consumed:
            continue
        ents, _ = extract_entities_with_stats(blocks)
        # URI của entity có chứa block id? thường không. Dùng label + page.
        consumed_txt = set()
        for b in blocks:
            bid = str(b.get("block_id") or "")
            if bid in consumed:
                consumed_txt.add(
                    (int(b.get("page_number", 0)), (b.get("normalized_text") or "").strip())
                )
        hits = [
            e for e in ents
            if e.kind == "vocabulary"
            and (int(getattr(e, "page_number", 0) or 0), (e.label or "").strip()) in consumed_txt
        ]
        if hits:
            print(f"   {store.name}: {len(hits)} vocabulary entities share a consumed block")
            for h in hits[:10]:
                print(f"      {h.instance_uri}  label={h.label!r}")
            total_regressed += len(hits)
    print(f"   total regression candidates: {total_regressed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
