#!/usr/bin/env python
"""PHASE 32 — đo tổ hợp bằng chứng M05.2: union page + Wordlist row.

Hai nguồn bằng chứng **đều do sách in ra**:

  A. headword và câu ở **cùng một trang** mà headword được in
     (multi-page entity của M03.3 ⇒ mọi trang đó hợp lệ);
  C. headword và câu ở **cùng một hàng** của bảng Wordlist — sách in
     cột ``Vocabulary`` cạnh cột ``Sentence patterns``.

Đo: bao nhiêu vocabulary entity có ít nhất một quan hệ từ A hoặc C, và
kiểm tra tỉ lệ chính xác trên các cặp C (câu có nhắc headword).
"""
from __future__ import annotations

import collections
import contextlib
import io
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.layout_regions import group_blocks_by_row  # noqa: E402
from src.ingestion.table_geometry import cell_center_x, cell_text  # noqa: E402
from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.kb.pipeline import run_pipeline  # noqa: E402
from src.mapping.relation_extractor import (  # noqa: E402
    EXAMPLE_KINDS,
    _is_sentence,
    _mentions,
    _tokens,
)


def _split_headwords(text: str) -> list[str]:
    out: list[str] = []
    for part in (text or "").split(","):
        part = part.strip().strip(".")
        if not part or len(_tokens(part)) > 3:
            continue
        out.append(part)
    return out


def _wordlist_pairs(page_blocks: list[dict]) -> set[tuple[str, str]]:
    """Các cặp (headword, câu) in ở cùng hàng bảng Wordlist."""
    rows = group_blocks_by_row(page_blocks)
    by_id = {str(b.get("block_id")): b for b in page_blocks}
    grid: list[list[dict]] = []
    for ids in rows.values():
        cells = [by_id[i] for i in ids if i in by_id]
        cells.sort(key=cell_center_x)
        grid.append(cells)

    header: dict[str, float] = {}
    for cells in grid:
        for c in cells:
            tl = cell_text(c).strip().lower()
            if tl == "vocabulary":
                header["vocabulary"] = cell_center_x(c)
            elif tl in ("sentence patterns", "sentence pattern"):
                header["sentence"] = cell_center_x(c)
        if "vocabulary" in header and "sentence" in header:
            break
    if "vocabulary" not in header or "sentence" not in header:
        return set()
    vx, sx = header["vocabulary"], header["sentence"]

    pairs: set[tuple[str, str]] = set()
    for cells in grid:
        if any(
            cell_text(c).strip().lower() in ("vocabulary", "sentence patterns")
            for c in cells
        ):
            continue
        vocab_cells = [
            c for c in cells if abs(cell_center_x(c) - vx) <= abs(cell_center_x(c) - sx)
        ]
        sent_cells = [
            c for c in cells if abs(cell_center_x(c) - vx) > abs(cell_center_x(c) - sx)
        ]
        if not vocab_cells or not sent_cells:
            continue
        heads: list[str] = []
        for c in vocab_cells:
            heads.extend(_split_headwords(cell_text(c)))
        for head in heads:
            for c in sent_cells:
                sent = cell_text(c)
                if _mentions(sent, head):
                    pairs.add((head, sent))
    return pairs


def main() -> int:
    a_total = c_total = union_total = 0
    vocab_total = 0
    c_pairs_total = 0
    c_pairs_matched_entity = 0
    examples: list[str] = []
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
        by_page: dict[int, list[dict]] = {}
        for b in blocks:
            by_page.setdefault(int(b.get("page_number") or 0), []).append(b)
        wl: set[tuple[str, str]] = set()
        for page_blocks in by_page.values():
            wl |= _wordlist_pairs(page_blocks)

        vocab_total += len(vocabs)
        per_ds[directory.name] += len(vocabs)
        labels = {v.label.lower() for v in vocabs}
        c_pairs_total += len(wl)
        c_pairs_matched_entity += len({h for h, _ in wl if h.lower() in labels})

        for v in vocabs:
            pages = set(getattr(v, "page_numbers", ()) or (v.page_number,))
            hit_a = any(
                c.page_number in pages and _mentions(c.label, v.label) for c in cands
            )
            hit_c = any(
                _mentions(sent, v.label) and h.lower() == v.label.lower()
                for h, sent in wl
            )
            if hit_a:
                a_total += 1
            if hit_c:
                c_total += 1
                if len(examples) < 12:
                    examples.append(
                        f"  C: {v.label!r} (page={v.page_number}) <- wordlist"
                    )
            if hit_a or hit_c:
                union_total += 1
    print(f"vocabulary total                 : {vocab_total}")
    print(f"A. union-page                    : {a_total}")
    print(f"C. wordlist row                  : {c_total}")
    print(f"A or C                           : {union_total}")
    print(f"wordlist pairs (raw)             : {c_pairs_total}")
    print(f"wordlist pairs whose headword is a published entity: {c_pairs_matched_entity}")
    print(f"per ds vocab: {dict(per_ds)}")
    for e in examples:
        print(e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
