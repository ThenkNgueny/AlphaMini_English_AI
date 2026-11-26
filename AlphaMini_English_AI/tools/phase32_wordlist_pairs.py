#!/usr/bin/env python
"""PHASE 32 — đo cặp headword ↔ câu trong **bảng Wordlist** (cùng hàng).

Sách in bảng Wordlist: cột ``Vocabulary`` và cột ``Sentence patterns``
nằm trên **cùng một hàng** ⇒ quan hệ headword ↔ câu mẫu do sách in ra.

Gán cột theo **x-reference** (như ``table_geometry``): header row cho
biết tâm cột; mỗi cell của hàng dữ liệu gán vào cột gần tâm nhất.
"""
from __future__ import annotations

import collections
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.layout_regions import group_blocks_by_row  # noqa: E402
from src.ingestion.table_geometry import cell_center_x, cell_text  # noqa: E402
from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.mapping.relation_extractor import _mentions, _tokens  # noqa: E402


def _split_headwords(text: str) -> list[str]:
    """Các headword trong một cell vocabulary (danh sách phân tách dấu phẩy)."""
    out: list[str] = []
    for part in (text or "").split(","):
        part = part.strip().strip(".")
        if not part:
            continue
        if len(_tokens(part)) > 3:
            continue
        out.append(part)
    return out


def _rows_of(page_blocks: list[dict]) -> list[list[dict]]:
    rows = group_blocks_by_row(page_blocks)
    by_id = {str(b.get("block_id")): b for b in page_blocks}
    out: list[list[dict]] = []
    for ids in rows.values():
        cells = [by_id[i] for i in ids if i in by_id]
        cells.sort(key=cell_center_x)
        out.append(cells)
    return out


def main() -> int:
    out: list[str] = []
    total = 0
    per_ds: collections.Counter[str] = collections.Counter()
    for directory in sorted((ROOT / "data" / "datasets").iterdir()):
        if not (directory / "dataset.json").is_file():
            continue
        _meta, blocks, _ = load_dataset(directory)
        by_page: dict[int, list[dict]] = {}
        for b in blocks:
            by_page.setdefault(int(b.get("page_number") or 0), []).append(b)

        for page, page_blocks in sorted(by_page.items()):
            rows = _rows_of(page_blocks)
            # Header row: names the columns.
            header: dict[str, float] = {}
            for cells in rows:
                for c in cells:
                    tl = cell_text(c).strip().lower()
                    if tl == "vocabulary":
                        header["vocabulary"] = cell_center_x(c)
                    elif tl in ("sentence patterns", "sentence pattern"):
                        header["sentence"] = cell_center_x(c)
                if "vocabulary" in header and "sentence" in header:
                    break
            if "vocabulary" not in header or "sentence" not in header:
                continue
            vx = header["vocabulary"]
            sx = header["sentence"]
            for cells in rows:
                if any(
                    cell_text(c).strip().lower() in ("vocabulary", "sentence patterns")
                    for c in cells
                ):
                    continue
                vocab_cells: list[dict] = []
                sent_cells: list[dict] = []
                for c in cells:
                    x = cell_center_x(c)
                    dv = abs(x - vx)
                    ds = abs(x - sx)
                    if dv <= ds:
                        vocab_cells.append(c)
                    else:
                        sent_cells.append(c)
                if not vocab_cells or not sent_cells:
                    continue
                heads: list[str] = []
                for c in vocab_cells:
                    heads.extend(_split_headwords(cell_text(c)))
                if not heads:
                    continue
                sentences = [cell_text(c) for c in sent_cells]
                for head in heads:
                    for sent in sentences:
                        if _mentions(sent, head):
                            total += 1
                            per_ds[directory.name] += 1
                            out.append(
                                f"  PAIR {head!r} <- {sent[:60]!r} (page={page})"
                            )
                            break

    out.insert(0, f"TOTAL PAIRS = {total}")
    out.insert(1, f"PER DS = {dict(per_ds)}")
    target = ROOT / "Test" / "phase32" / "evidence" / "wordlist_pairs.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(out), encoding="utf-8")
    print(f"TOTAL PAIRS = {total}")
    print(f"PER DS = {dict(per_ds)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
