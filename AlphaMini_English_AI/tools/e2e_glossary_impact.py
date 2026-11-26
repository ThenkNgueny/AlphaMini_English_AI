#!/usr/bin/env python
"""End-to-end effect of PHASE 28: canonical -> writer -> KB graph.

The Dataset JSON on disk stores the *result* of an earlier run, so it
cannot show what the current code publishes.  This tool walks the
**real** path of the pipeline:

    canonical blocks
      -> ``_serialize_page_blocks``   (the Dataset writer)
      -> ``run_pipeline``              (the KB pipeline)
      -> the graph

and reports, per Dataset, how many ``ex:VocabularyItem`` the graph
holds, how many carry a Vietnamese translation and how many carry a
phonetic transcription.

The *before* run switches the PHASE 28 fixes off by monkey-patching the
exact functions they changed, so both runs read the same canonical data
and the difference is caused by the code alone.

Read-only: nothing is published and no file is written.

Usage::

    .venv/Scripts/python.exe tools/e2e_glossary_impact.py
"""
from __future__ import annotations

import collections
import contextlib
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rdflib import RDF, URIRef  # noqa: E402

from src.ingestion import content_taxonomy as ct  # noqa: E402
from src.ingestion import layout_regions as lr  # noqa: E402
from src.ingestion.dataset_writer import (  # noqa: E402
    _page_height_px,
    _serialize_page_blocks,
)
from src.kb.pipeline import run_pipeline  # noqa: E402
from src.mapping import entity_extractor as ee  # noqa: E402

sys.path.insert(0, str(ROOT / "tools"))
from p28_baseline_shim import install as _install_baseline  # noqa: E402
from p28_baseline_shim import uninstall as _uninstall_baseline  # noqa: E402

EX = "https://alphamini.edu.vn/ontology#"


def _old_band_tolerance(rect, row_rects):
    """The band tolerance before PHASE 28."""
    top = max(r[1] for r in row_rects)
    bottom = min(r[3] for r in row_rects)
    if bottom > top:
        return bottom - top
    if (
        abs(rect[1] - top) <= lr.FLAT_BAND_TOLERANCE
        and abs(rect[3] - bottom) <= lr.FLAT_BAND_TOLERANCE
    ):
        return 1.0
    return 0.0


def _old_table_cell_ids(blocks):
    """Before PHASE 28 every cell could be merged with the one above."""
    return set()


_ORIGINAL = {
    "band": lr._band_tolerance,
    "table_cells": lr._table_cell_ids,
    "classify": ct.classify_block,
    "extract": ee._extract_vocabulary,
}


def _disable_fixes():
    """Install the pre-PHASE-28 behaviour."""
    _install_baseline()


def _enable_fixes():
    """Restore the behaviour of the code on disk."""
    _uninstall_baseline()


def _canonical_blocks() -> list[tuple[str, list[dict], str, int, float | None]]:
    """The canonical blocks of every source, grouped by page."""
    import json

    out: list[tuple[str, list[dict], str, int, float | None]] = []
    root = ROOT / "data" / "canonical"
    for directory in sorted(root.iterdir()):
        canonical = directory / "canonical.json"
        if not canonical.is_file():
            continue
        payload = json.loads(canonical.read_text(encoding="utf-8"))
        book = payload.get("book") or {}
        blocks_by_page: dict[int, list[dict]] = collections.defaultdict(list)
        for block in payload.get("blocks") or []:
            page = block.get("page_number")
            if page is None:
                continue
            blocks_by_page[int(page)].append(block)
        for page in payload.get("pages") or []:
            number = int(page.get("page_number") or 0)
            out.append(
                (
                    directory.name,
                    blocks_by_page.get(number, []),
                    str(book.get("source_filename") or ""),
                    int(book.get("source_page_count") or book.get("total_pages") or 0),
                    _page_height_px(page, book),
                )
            )
    return out


def _run() -> tuple[list[str], int, int, collections.Counter, collections.Counter]:
    labels: list[str] = []
    translated = 0
    phonetic = 0
    per_source: collections.Counter = collections.Counter()
    per_kind: collections.Counter = collections.Counter()
    for source, blocks, filename, total_pages, page_height in _canonical_blocks():
        if not blocks:
            continue
        by_page: dict[int, list[dict]] = collections.defaultdict(list)
        for block in blocks:
            by_page[int(block.get("page_number") or 0)].append(block)
        serialized: list[dict] = []
        for number, page_blocks in sorted(by_page.items()):
            serialized.extend(
                _serialize_page_blocks(
                    number,
                    page_blocks,
                    source_filename=filename,
                    page_height=page_height,
                )
            )
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(buf):
            result = run_pipeline(
                serialized,
                pdf_filename=filename or None,
                total_pages=total_pages or None,
            )
        graph = result["graph"]
        for instance, cls in graph.subject_objects(RDF.type):
            local = str(cls).rsplit("#", 1)[-1]
            per_kind[local] += 1
            if local != "VocabularyItem":
                continue
            values = [
                str(o) for o in graph.objects(instance, URIRef(EX + "labelEn"))
            ]
            if values:
                labels.append(values[0])
                per_source[source] += 1
            if list(graph.objects(instance, URIRef(EX + "translationVi"))):
                translated += 1
            if list(graph.objects(instance, URIRef(EX + "phonetic"))):
                phonetic += 1
    return sorted(labels), translated, phonetic, per_source, per_kind


def main() -> int:
    print("=== BEFORE (PHASE 28 fixes disabled) ===")
    _disable_fixes()
    before, before_tr, before_ph, before_src, before_kind = _run()
    print(f"  VocabularyItem : {len(before)}")
    print(f"  translationVi  : {before_tr}")
    print(f"  phonetic       : {before_ph}")
    for source, count in before_src.most_common():
        print(f"    {source}: {count}")
    print(f"  entity kinds   : {dict(before_kind.most_common())}")
    _enable_fixes()

    print()
    print("=== AFTER (code on disk) ===")
    after, after_tr, after_ph, after_src, after_kind = _run()
    print(f"  VocabularyItem : {len(after)}")
    print(f"  translationVi  : {after_tr}")
    print(f"  phonetic       : {after_ph}")
    for source, count in after_src.most_common():
        print(f"    {source}: {count}")
    print(f"  entity kinds   : {dict(after_kind.most_common())}")

    before_set = set(before)
    after_set = set(after)
    gained = sorted(after_set - before_set)
    lost = sorted(before_set - after_set)
    print()
    print(f"gained ({len(gained)}):")
    for label in gained[:100]:
        print(f"    {label!r}")
    print(f"lost ({len(lost)}):")
    for label in lost[:100]:
        print(f"    {label!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
