#!/usr/bin/env python
"""PHASE 32 — đo giả thuyết: dùng page_numbers UNION thay vì page_number chính.

M03.3 đã cho entity nhiều trang (``EntitySuggestion.page_numbers``).
``relation_extractor`` hiện chỉ so ``page_number`` (trang chính) với
câu ứng viên → bỏ sót quan hệ khi câu nằm ở **trang tiếp theo của
cùng một mục từ vựng**.

Đo trên corpus thật: bao nhiêu quan hệ lấu được khi so theo tập trang
union của cả hai vế.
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
from src.mapping.relation_extractor import (  # noqa: E402
    EXAMPLE_KINDS,
    _candidate_rank,
    _is_sentence,
    _mentions,
)

OUT = ROOT / "Test" / "phase32" / "evidence"
OUT.mkdir(parents=True, exist_ok=True)


def pages_of(e) -> set[int]:
    """Tập trang của entity: union của ``page_numbers`` và ``page_number``."""
    out = {int(e.page_number)}
    out.update(int(p) for p in (e.page_numbers or ()))
    return out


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
        candidates = [
            e
            for e in entities
            if e.kind in EXAMPLE_KINDS and _is_sentence(e.label)
        ]

        for v in vocabs:
            stats["vocab"] += 1
            vp = pages_of(v)
            if len(vp) > 1:
                stats["vocab_multi_page"] += 1

            # (a) quy tắc hiện tại: chỉ trang chính
            best_primary = None
            for c in candidates:
                if int(c.page_number) != int(v.page_number):
                    continue
                if not _mentions(c.label, v.label):
                    continue
                if best_primary is None or _candidate_rank(c) < _candidate_rank(best_primary):
                    best_primary = c

            # (b) quy tắc union: trang nào của entity ∩ trang ứng viên
            best_union = None
            for c in candidates:
                if not (pages_of(c) & vp):
                    continue
                if not _mentions(c.label, v.label):
                    continue
                if best_union is None or _candidate_rank(c) < _candidate_rank(best_union):
                    best_union = c

            if best_primary is not None:
                stats["hit_primary"] += 1
            if best_union is not None:
                stats["hit_union"] += 1
            if best_union is not None and best_primary is None:
                stats["gain_union_only"] += 1
                if len(samples) < 40:
                    samples.append(
                        {
                            "ds": ds_id,
                            "vocab": v.label,
                            "vocab_pages": sorted(vp),
                            "example": best_union.label[:70],
                            "example_pages": sorted(pages_of(best_union)),
                            "example_kind": best_union.kind,
                        }
                    )
            if best_primary is not None and best_union is not None:
                if best_primary.instance_uri != best_union.instance_uri:
                    stats["union_changes_choice"] += 1

    print("=== so sánh primary vs union ===")
    for k in sorted(stats):
        print(f"  {k:26} {stats[k]}")
    print()
    print("=== mẫu gain (union only) ===")
    for s in samples:
        print("  " + json.dumps(s, ensure_ascii=False))

    (OUT / "m05_union_probe.json").write_text(
        json.dumps({"stats": dict(stats), "samples": samples}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\nwritten {OUT / 'm05_union_probe.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
