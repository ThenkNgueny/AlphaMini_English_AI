#!/usr/bin/env python
"""PHASE 32 — trần tối đa quan hệ M05.2 + kiểm chứng cặp Wordlist.

Câu hỏi: sau khi dùng union ``page_numbers``, còn bao nhiêu vocabulary
entity **không** có quan hệ, và vì sao?  Ba mức:

  A. union page (đã patch)      : câu trên 1 trang mà headword được in
  B. union + cùng Dataset       : bỏ ràng buộc trang (trần tối đa)
  C. Wordlist row               : cặp in ra ở bảng Wordlist

B để **đo trần**, không phải để publish — bỏ ràng buộc trang sẽ tạo
quan hệ không có bằng chứng nguồn.
"""
from __future__ import annotations

import collections
import contextlib
import io
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.kb.pipeline import run_pipeline  # noqa: E402
from src.mapping.relation_extractor import (  # noqa: E402
    EXAMPLE_KINDS,
    _is_sentence,
    _mentions,
)


def main() -> int:
    a_total = b_total = 0
    vocab_total = 0
    b_only: list[dict] = []
    per_ds: collections.Counter[str] = collections.Counter()
    for directory in sorted((ROOT / "data" / "datasets").iterdir()):
        if not (directory / "dataset.json").is_file():
            continue
        meta, blocks, _ = load_dataset(directory)
        buffer = io.StringIO()
        with contextlib.redirect_stderr(buffer), contextlib.redirect_stdout(buffer):
            result = run_pipeline(
                blocks,
                pdf_filename=meta.get("source_filename"),
                total_pages=int(meta.get("total_pages") or 0) or None,
            )
        entities = result["entities"]
        vocabs = [e for e in entities if e.kind == "vocabulary"]
        cands = [
            e
            for e in entities
            if e.kind in EXAMPLE_KINDS and _is_sentence(e.label)
        ]
        vocab_total += len(vocabs)
        per_ds[directory.name] += len(vocabs)
        for v in vocabs:
            pages = set(getattr(v, "page_numbers", ()) or (v.page_number,))
            hit_a = [
                c for c in cands if c.page_number in pages and _mentions(c.label, v.label)
            ]
            hit_b = [c for c in cands if _mentions(c.label, v.label)]
            if hit_a:
                a_total += 1
            if hit_b:
                b_total += 1
                if not hit_a:
                    b_only.append(
                        {
                            "ds": directory.name,
                            "vocab": v.label,
                            "pages": sorted(pages),
                            "example_pages": sorted({c.page_number for c in hit_b}),
                            "example": hit_b[0].label[:50],
                        }
                    )
    print(f"vocabulary total          : {vocab_total}")
    print(f"A. hit tren trang cua entity: {a_total}")
    print(f"B. hit o bat ky trang        : {b_total}")
    print(f"B-only (khong co bang chung trang): {len(b_only)}")
    print(f"per ds vocab: {dict(per_ds)}")
    import json

    target = ROOT / "Test" / "phase32" / "evidence" / "m05_ceiling.json"
    target.write_text(
        json.dumps(b_only, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"written {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
