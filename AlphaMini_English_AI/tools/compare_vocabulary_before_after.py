#!/usr/bin/env python
"""Compare the published ``ex:VocabularyItem`` of the corpus, old vs new.

The comparison runs the **real** pipeline twice in one process:

* ``BEFORE`` — the PHASE 28 fixes are switched **off** by monkey-patching
  the exact functions they changed;
* ``AFTER`` — the code as it is on disk.

Both runs read the same Dataset, so the difference is caused by the code
alone.

Read-only: nothing is published.

Usage::

    .venv/Scripts/python.exe tools/compare_vocabulary_before_after.py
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
from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.kb.pipeline import run_pipeline  # noqa: E402
from src.mapping import entity_extractor as ee  # noqa: E402

EX = "https://alphamini.edu.vn/ontology#"


# ---------------------------------------------------------------- old code
def _old_band_tolerance(rect, row_rects):
    """The band tolerance before PHASE 28: it claimed any overlap."""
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
    lr._band_tolerance = _old_band_tolerance
    lr._table_cell_ids = _old_table_cell_ids

    original_classify = _ORIGINAL["classify"]

    def classify_without_table_role(*args, **kwargs):
        kwargs.pop("table_role", None)
        return original_classify(*args, **kwargs)

    ct.classify_block = classify_without_table_role

    original_extract = _ORIGINAL["extract"]

    def extract_without_table_attributes(block, related):
        # The old extractor ignored the attributes of the table row and
        # rejected every single-word headword that opens a sentence.
        import re

        stripped = dict(block)
        stripped.pop("table_attributes", None)
        entity = original_extract(stripped, related)
        if entity is None:
            return None
        return entity

    ee._extract_vocabulary = extract_without_table_attributes


def _enable_fixes():
    lr._band_tolerance = _ORIGINAL["band"]
    lr._table_cell_ids = _ORIGINAL["table_cells"]
    ct.classify_block = _ORIGINAL["classify"]
    ee._extract_vocabulary = _ORIGINAL["extract"]


def _run() -> tuple[list[str], int, int]:
    labels: list[str] = []
    translated = 0
    phonetic = 0
    for directory in sorted((ROOT / "data" / "datasets").iterdir()):
        if not (directory / "dataset.json").is_file():
            continue
        dataset_json, blocks, _report = load_dataset(directory)
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(buf):
            result = run_pipeline(
                blocks,
                pdf_filename=dataset_json.get("source_filename"),
                total_pages=int(dataset_json.get("total_pages") or 0) or None,
            )
        graph = result["graph"]
        for instance, cls in graph.subject_objects(RDF.type):
            if str(cls) != EX + "VocabularyItem":
                continue
            values = [
                str(o) for o in graph.objects(instance, URIRef(EX + "labelEn"))
            ]
            if values:
                labels.append(values[0])
            if list(graph.objects(instance, URIRef(EX + "translationVi"))):
                translated += 1
            if list(graph.objects(instance, URIRef(EX + "phonetic"))):
                phonetic += 1
    return sorted(labels), translated, phonetic


def main() -> int:
    print("=== BEFORE (PHASE 28 fixes disabled) ===")
    _disable_fixes()
    before, before_tr, before_ph = _run()
    print(f"  VocabularyItem : {len(before)}")
    print(f"  translationVi  : {before_tr}")
    print(f"  phonetic       : {before_ph}")
    _enable_fixes()

    print()
    print("=== AFTER (code on disk) ===")
    after, after_tr, after_ph = _run()
    print(f"  VocabularyItem : {len(after)}")
    print(f"  translationVi  : {after_tr}")
    print(f"  phonetic       : {after_ph}")

    before_set = set(before)
    after_set = set(after)
    gained = sorted(after_set - before_set)
    lost = sorted(before_set - after_set)
    print()
    print(f"gained ({len(gained)}): {gained[:80]}")
    print(f"lost   ({len(lost)}): {lost[:80]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
