#!/usr/bin/env python
"""PHASE 32 — vì sao vocabulary cùng trang vẫn không khớp câu ví dụ?

In, cho từng vocabulary entity, MỌI entity dạy được trên các trang của nó
kèm lý do khớp / không khớp.  Dùng để tìm quy tắc bỏ sót, không đoán.
"""
from __future__ import annotations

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
    out: list[str] = []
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
        if not vocabs:
            continue
        out.append(f"##### {directory.name}  vocab={len(vocabs)}")
        for v in vocabs[:8]:
            pages = tuple(getattr(v, "page_numbers", ()) or (v.page_number,))
            out.append(f"  VOCAB {v.label!r} page={v.page_number} pages={pages}")
            same = [
                e
                for e in entities
                if e.kind in EXAMPLE_KINDS and e.page_number in pages
            ]
            if not same:
                out.append("      (khong co entity day hoc tren cac trang nay)")
            for c in same[:12]:
                is_sent = _is_sentence(c.label)
                hit = _mentions(c.label, v.label)
                out.append(
                    f"      kind={c.kind:16s} ro={c.reading_order:3d} "
                    f"page={c.page_number} sent={is_sent} hit={hit} "
                    f"| {c.label[:60]!r}"
                )
    target = ROOT / "Test" / "phase32" / "evidence" / "m05_why_missed.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(out), encoding="utf-8")
    print(f"written {target} ({len(out)} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
