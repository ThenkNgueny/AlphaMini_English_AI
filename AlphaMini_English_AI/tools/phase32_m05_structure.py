#!/usr/bin/env python
"""PHASE 32 — đo cấu trúc để tìm quy tắc ghép headword ↔ ví dụ có căn cứ.

Với mỗi vocabulary entity, tìm mọi block trong CÙNG Dataset có chứa
headword (không giới hạn trang), rồi đo:
  - content_type của block chứa headword;
  - region;
  - khoảng cách trang;
  - có chung ``related_node_uri`` / ``parent_block_id`` không.

Mục tiêu: tìm tín hiệu **in ra trong nguồn** (không phải heuristic
trang±N) để quyết định quan hệ nào là thật.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.mapping.entity_extractor import extract_entities  # noqa: E402
from src.mapping.relation_extractor import _mentions, _tokens  # noqa: E402

OUT = ROOT / "Test" / "phase32" / "evidence"
OUT.mkdir(parents=True, exist_ok=True)


def main() -> int:
    stats: collections.Counter[str] = collections.Counter()
    samples: list[dict] = []

    for directory in sorted((ROOT / "data" / "datasets").iterdir()):
        if not (directory / "dataset.json").is_file():
            continue
        ds_id = directory.name
        _meta, blocks, _ = load_dataset(directory)
        entities = extract_entities(blocks)
        vocabs = [e for e in entities if e.kind == "vocabulary"]

        # index block theo text để tìm nơi headword xuất hiện
        by_text: list[dict] = []
        for b in blocks:
            text = str(b.get("text") or "")
            if text.strip():
                by_text.append(b)

        for v in vocabs:
            stats["vocab_entities"] += 1
            hits = []
            for b in by_text:
                text = str(b.get("text") or "")
                if _mentions(text, v.label):
                    hits.append(b)
            if not hits:
                stats["vocab_no_mention_anywhere"] += 1
                continue
            stats["vocab_with_mention"] += 1
            # block chứa headword có phải chính block vocabulary không?
            own = [b for b in hits if str(b.get("block_id")) == v.block_id]
            if own:
                stats["mention_in_own_block"] += 1
            ctypes = collections.Counter(
                str(b.get("content_type") or "?") for b in hits
            )
            # có block nào là "câu dạng được" (khác chính nó) không?
            other = [
                b
                for b in hits
                if str(b.get("block_id")) != v.block_id
                and len(_tokens(str(b.get("text") or ""))) >= 2
            ]
            if other:
                stats["vocab_has_other_sentence_mention"] += 1
                for b in other:
                    stats[f"other_type_{b.get('content_type')}"] += 1
                    delta = int(b.get("page_number", 0)) - v.page_number
                    stats[f"page_delta_{delta:+d}" if -3 <= delta <= 3 else "page_delta_other"] += 1
                    same_region = str(b.get("region") or "") == str(
                        next(
                            (
                                x.get("region")
                                for x in blocks
                                if str(x.get("block_id")) == v.block_id
                            ),
                            "",
                        )
                    )
                    if same_region:
                        stats["other_same_region"] += 1
                    if len(samples) < 60:
                        samples.append(
                            {
                                "ds": ds_id,
                                "vocab": v.label,
                                "vocab_page": v.page_number,
                                "vocab_region": next(
                                    (
                                        x.get("region")
                                        for x in blocks
                                        if str(x.get("block_id")) == v.block_id
                                    ),
                                    None,
                                ),
                                "hit_text": str(b.get("text") or "")[:80],
                                "hit_type": b.get("content_type"),
                                "hit_page": b.get("page_number"),
                                "hit_region": b.get("region"),
                                "delta": delta,
                                "same_region": same_region,
                            }
                        )
            else:
                stats["vocab_only_own_block"] += 1
            for ct, n in ctypes.items():
                stats[f"mention_type_{ct}"] += n

    print("=== stats ===")
    for k, v in sorted(stats.items()):
        print(f"  {k:44} {v}")
    print()
    print("=== samples (60) ===")
    for s in samples:
        print("  " + json.dumps(s, ensure_ascii=False))

    (OUT / "m05_structure.json").write_text(
        json.dumps({"stats": dict(stats), "samples": samples}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\nwritten {OUT / 'm05_structure.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
