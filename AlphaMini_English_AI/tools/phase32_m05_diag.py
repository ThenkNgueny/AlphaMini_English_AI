#!/usr/bin/env python
"""PHASE 32 — chẩn đoán M05.2: tại sao exampleSentence chỉ có 15 triple.

Đo trên corpus thật, không hard-code sách/headword/count:
  1. vocabulary entity thật sự được trích (sau dedup)
  2. ứng viên example trên CÙNG trang
  3. ứng viên có nhắc headword (token match)
  4. vocabulary nằm ở trang nào, ví dụ nằm ở trang nào (lệch trang?)

Usage:
    .venv/Scripts/python.exe tools/phase32_m05_diag.py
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
    _is_sentence,
    _mentions,
)


def main() -> int:
    datasets_root = ROOT / "data" / "datasets"
    n_vocab = 0
    n_vocab_unique = 0
    n_with_same_page_cand = 0
    n_with_mention_same_page = 0
    n_with_mention_any_page = 0
    n_vocab_no_cand_on_page = 0
    kind_counter: collections.Counter[str] = collections.Counter()
    near_misses: list[dict] = []
    report: list[dict] = []

    for directory in sorted(datasets_root.iterdir()):
        if not (directory / "dataset.json").is_file():
            continue
        _meta, blocks, _ = load_dataset(directory)
        entities = extract_entities(blocks)
        vocabs = [e for e in entities if e.kind == "vocabulary"]
        cands = [e for e in entities if e.kind in EXAMPLE_KINDS and _is_sentence(e.label)]
        kind_counter.update(e.kind for e in entities)
        n_vocab += len(vocabs)
        n_vocab_unique += len({e.stable_key for e in vocabs})

        by_page: dict[int, list] = collections.defaultdict(list)
        for c in cands:
            by_page[c.page_number].append(c)

        for v in vocabs:
            same_page = by_page.get(v.page_number, [])
            hit = None
            for c in same_page:
                if _mentions(c.label, v.label):
                    hit = c
                    break
            if same_page:
                n_with_same_page_cand += 1
            else:
                n_vocab_no_cand_on_page += 1
            if hit is not None:
                n_with_mention_same_page += 1
                continue
            # near miss: headword có trong ví dụ ở trang khác?
            other = None
            for c in cands:
                if _mentions(c.label, v.label):
                    other = c
                    break
            if other is not None:
                n_with_mention_any_page += 1
                if len(near_misses) < 12:
                    near_misses.append(
                        {
                            "vocab": v.label,
                            "vocab_page": v.page_number,
                            "example": other.label,
                            "example_page": other.page_number,
                            "example_kind": other.kind,
                        }
                    )
            else:
                # có cùng trang nhưng không nhắc -> thử khớp "gần" (suffix)
                for c in same_page:
                    head = v.label.lower().split()
                    low = c.label.lower()
                    if head and head[0] in low.split():
                        if len(near_misses) < 24:
                            near_misses.append(
                                {
                                    "vocab": v.label,
                                    "vocab_page": v.page_number,
                                    "example": c.label,
                                    "example_page": c.page_number,
                                    "example_kind": c.kind,
                                    "note": "headword-prefix-token-present",
                                }
                            )
                        break

    print("=== entity kinds sau extract_entities ===")
    for k, v in kind_counter.most_common():
        print(f"  {k:22} {v}")
    print()
    print("=== M05.2 coverage ===")
    print(f"vocabulary entity (thoát dedup) : {n_vocab}")
    print(f"vocabulary stable_key unique      : {n_vocab_unique}")
    print(f"vocabulary có ứng viên cùng trang : {n_with_same_page_cand}")
    print(f"vocabulary KHÔNG có ứng viên trang: {n_vocab_no_cand_on_page}")
    print(f"nhắc headword, cùng trang (KHỚP) : {n_with_mention_same_page}")
    print(f"nhắc headword, trang khác         : {n_with_mention_any_page}")
    print()
    print("=== near-miss (mẫu, không hard-code) ===")
    for row in near_misses[:20]:
        print("  " + json.dumps(row, ensure_ascii=False))

    out = ROOT / "Test" / "phase32" / "evidence"
    out.mkdir(parents=True, exist_ok=True)
    (out / "m05_diag.json").write_text(
        json.dumps(
            {
                "entity_kinds": dict(kind_counter),
                "vocab_entities": n_vocab,
                "vocab_unique": n_vocab_unique,
                "vocab_with_same_page_candidate": n_with_same_page_cand,
                "vocab_without_same_page_candidate": n_vocab_no_cand_on_page,
                "mention_same_page": n_with_mention_same_page,
                "mention_other_page": n_with_mention_any_page,
                "near_misses": near_misses[:24],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\nwritten {out / 'm05_diag.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
