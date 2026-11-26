#!/usr/bin/env python
"""PHASE 32 — đo hàng/cột của bảng Wordlist (trang index).

Wordlist in: cột ``Vocabulary`` (nhiều headword, cách nhau dấu phẩy) và
cột ``Sentence patterns`` — hai cột **cùng hàng** ⇒ quan hệ headword ↔ câu
mẫu do sách in ra.  Probe: với mỗi hàng, các cell nào thuộc cột nào.
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.layout_regions import group_blocks_by_row  # noqa: E402
from src.ingestion.table_geometry import cell_center_x, cell_text  # noqa: E402
from src.kb.dataset_loader import load_dataset  # noqa: E402


def main() -> int:
    out: list[str] = []
    for directory in sorted((ROOT / "data" / "datasets").iterdir()):
        if not (directory / "dataset.json").is_file():
            continue
        _meta, blocks, _ = load_dataset(directory)
        by_page: dict[int, list[dict]] = {}
        for b in blocks:
            by_page.setdefault(int(b.get("page_number") or 0), []).append(b)

        for page, page_blocks in sorted(by_page.items()):
            # A wordlist page holds a grid: many cells on shared baselines.
            rows = group_blocks_by_row(page_blocks)
            if len(rows) < 3:
                continue
            widths = sorted({len(ids) for ids in rows.values()}, reverse=True)
            if not widths or widths[0] < 4:
                continue
            by_id = {str(b.get("block_id")): b for b in page_blocks}
            out.append(f"##### {directory.name} page={page} rows={len(rows)}")
            for ids in list(rows.values())[:14]:
                cells = sorted(
                    (by_id[i] for i in ids if i in by_id),
                    key=lambda b: cell_center_x(b),
                )
                rendered = " | ".join(
                    f"{(cell_text(c) or '')[:34]!r}[{c.get('content_type','')}]"
                    for c in cells
                )
                out.append(f"   {rendered}")

    target = ROOT / "Test" / "phase32" / "evidence" / "wordlist_rows.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(out), encoding="utf-8")
    print(f"written {target} ({len(out)} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
