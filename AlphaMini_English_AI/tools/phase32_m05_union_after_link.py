#!/usr/bin/env python
"""PHASE 32 — đo trên entities SAU link (đúng đầu vào của triple_builder).

Giả thuyết: ``relation_extractor`` nhóm ứng viên theo ``entity.page_number``
(trang chính), trong khi M03.3 đã gom entity nhiều trang vào ``page_numbers``.
Câu ví dụ in ở trang B mà bản ghi đầu tiên của nó ở trang A ⇒ bị bỏ sót.

Đo: cùng corpus, so sánh match theo ``page_number`` vs ``page_numbers``.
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
from src.mapping.relation_extractor import _is_sentence  # noqa: E402
from src.mapping.relation_extractor import _mentions  # noqa: E402
from src.mapping.relation_extractor import EXAMPLE_KINDS  # noqa: E402

EX = "https://alphamini.edu.vn/ontology#"


def main() -> int:
    datasets_root = ROOT / "data" / "datasets"
    primary_hits = 0
    union_hits = 0
    vocab_total = 0
    union_gain: list[dict] = []
    per_dataset: dict[str, dict] = {}

    for directory in sorted(datasets_root.iterdir()):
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
        by_page: dict[int, list] = {}
        for c in cands:
            by_page.setdefault(c.page_number, []).append(c)
        by_union: dict[int, list] = {}
        for c in cands:
            for p in getattr(c, "page_numbers", ()) or (c.page_number,):
                by_union.setdefault(int(p), []).append(c)

        p_hit = u_hit = 0
        for v in vocabs:
            vocab_total += 1
            p_set = {c.instance_uri for c in by_page.get(v.page_number, [])
                     if _mentions(c.label, v.label)}
            u_set = {c.instance_uri for c in by_union.get(v.page_number, [])
                     if _mentions(c.label, v.label)}
            # union of all pages the vocabulary appears on
            u_all: set[str] = set()
            for p in getattr(v, "page_numbers", ()) or (v.page_number,):
                for c in by_union.get(int(p), []):
                    if _mentions(c.label, v.label):
                        u_all.add(c.instance_uri)
            if p_set:
                primary_hits += 1
                p_hit += 1
            if u_all:
                union_hits += 1
                u_hit += 1
            if u_all and not p_set:
                union_gain.append({
                    "dataset": directory.name,
                    "vocab": v.label,
                    "vocab_page": v.page_number,
                    "vocab_pages": list(getattr(v, "page_numbers", ()) or ()),
                    "examples": sorted({
                        c.label for c in cands
                        if c.instance_uri in u_all
                    })[:3],
                })
        per_dataset[directory.name] = {
            "vocab": len(vocabs),
            "primary": p_hit,
            "union": u_hit,
        }

    print("=== so sanh (entities sau link) ===")
    print(f"  vocabulary total        : {vocab_total}")
    print(f"  match theo page_number  : {primary_hits}")
    print(f"  match theo page_numbers : {union_hits}")
    print(f"  GAIN (chi union khop)   : {len(union_gain)}")
    for name, stat in per_dataset.items():
        print(f"  {name}: {stat}")
    print()
    print("=== mau gain ===")
    for row in union_gain[:20]:
        print("  ", row)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
