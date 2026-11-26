#!/usr/bin/env python
"""Counterfactual cho Fix #1: heading-consumed block có thật sự là vocabulary?

Fix #1 bỏ các block mà heading detector đã tiêu thụ khỏi vocabulary
extraction.  Điều đó chỉ đúng nếu những block đó **không** phải headword.

Câu hỏi đo ở đây (counterfactual, không sửa source):
  với mỗi block bị heading consume, nếu ta ép extractor chạy như thể
  block đó **chưa** bị consume, nó có sinh ra VocabularyItem không?

  * Có  → Fix #1 đã xoá mất vocabulary thật ⇒ fix quá rộng.
  * Không → block đó là structure, suppression đúng.

Chạy trên mọi canonical store.  Read-only.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.structure.heading_detector import detect_headings  # noqa: E402
from src.mapping import entity_extractor as ee  # noqa: E402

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

    kinds = Counter()
    losers = []
    total_consumed = 0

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
        by_id = {str(b.get("block_id") or ""): b for b in blocks}
        for bid in consumed:
            b = by_id.get(bid)
            if b is None:
                continue
            total_consumed += 1
            # Counterfactual: ép chạy mọi extractor lên block này.
            produced = None
            for name in ("_extract_vocabulary", "_extract_track", "_extract_phonics",
                         "_extract_sentence_pair"):
                fn = getattr(ee, name, None)
                if fn is None:
                    continue
                if name == "_extract_sentence_pair":
                    try:
                        ent = fn(blocks, list(blocks).index(b), None)
                    except Exception:
                        ent = None
                else:
                    try:
                        ent = fn(b, None)
                    except Exception:
                        ent = None
                if ent is not None:
                    produced = (name, ent)
                    break
            if produced is None:
                kinds["<no entity>"] += 1
            else:
                name, ent = produced
                kinds[f"{name}:{ent.kind}"] += 1
                if ent.kind == "vocabulary":
                    losers.append((store.name, bid, ent.label, ent.label_alt))

    print(f"total heading-consumed blocks: {total_consumed}")
    print("\n=== counterfactual: entity nếu KHÔNG bị suppress ===")
    for k, n in kinds.most_common():
        print(f"   {n:6d}  {k}")

    print(f"\n=== vocabulary thực sự bị mất: {len(losers)} ===")
    for s, bid, label, alt in losers[:40]:
        print(f"   {s}  {bid}  label={label!r} alt={alt!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
