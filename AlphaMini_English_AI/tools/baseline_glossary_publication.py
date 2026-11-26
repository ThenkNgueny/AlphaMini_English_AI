#!/usr/bin/env python
"""Baseline of the glossary table: what does the *current* code publish?

Runs the real pipeline (dry run, no publish) on every Dataset and
reports, for the glossary pages:

* how many **headword** cells the table holds (found geometrically — the
  column left of the phonetic column);
* how many ``ex:VocabularyItem`` the pipeline produces **on that page**;
* which labels those items carry.

The headword list comes from the *columns* of the page, so the number
does not depend on the taxonomy being right — that is the point: it is
the ground truth the fix has to reach.

Read-only: nothing is published, the production graphs are not touched.
"""
from __future__ import annotations

import collections
import contextlib
import io
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rdflib import RDF, URIRef  # noqa: E402

from src.ingestion import layout_regions as lr  # noqa: E402
from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.kb.pipeline import run_pipeline  # noqa: E402

EX = "https://alphamini.edu.vn/ontology#"

RE_PHONETIC = re.compile(r"^[/\[].*[/\]]$")
RE_UNIT_MARKER = re.compile(r"^[Uu∪Ｕ]\s*\d{1,2}$")
RE_VI = re.compile(r"[àáảãạăâêôơưđÀÁẢÃẠĂÂÊÔƠƯĐ]")


def _rect(b: dict):
    return lr._to_rect((b.get("layout") or {}).get("bbox"))


def _center_x(b: dict) -> float:
    rect = _rect(b)
    if rect is None:
        return 0.0
    return (rect[0] + rect[2]) / 2


def _columns(blocks: list[dict]) -> list[tuple[float, float]]:
    xs = sorted(_center_x(b) for b in blocks if _rect(b))
    if not xs:
        return []
    gaps = [(xs[i + 1] - xs[i], xs[i], xs[i + 1]) for i in range(len(xs) - 1)]
    median = sorted(g[0] for g in gaps)[len(gaps) // 2] if gaps else 0.0
    threshold = max(60.0, median * 3)
    columns: list[tuple[float, float]] = []
    start = prev = xs[0]
    for gap, a, b in gaps:
        if gap > threshold:
            columns.append((start, prev))
            start = b
        prev = b
    columns.append((start, prev))
    return columns


def _col_of(columns, x: float) -> int:
    for i, (lo, hi) in enumerate(columns):
        if lo - 5 <= x <= hi + 5:
            return i
    return min(
        range(len(columns)),
        key=lambda i: min(abs(x - columns[i][0]), abs(x - columns[i][1])),
    )


def _role(text: str) -> str:
    if RE_PHONETIC.match(text):
        return "phonetic"
    if RE_UNIT_MARKER.match(text):
        return "unit_marker"
    if RE_VI.search(text):
        return "gloss"
    return "headword"


def glossary_headwords(blocks: list[dict]) -> list[str] | None:
    """The headwords of a glossary table, found by its column geometry."""
    columns = _columns(blocks)
    if len(columns) < 3:
        return None
    roles: dict[int, str] = {}
    counts: dict[int, Counter] = {}
    for idx, (lo, hi) in enumerate(columns):
        texts = [
            (b.get("normalized_text") or "").strip()
            for b in blocks
            if _rect(b) and lo - 5 <= _center_x(b) <= hi + 5
        ]
        texts = [t for t in texts if t]
        if not texts:
            continue
        kinds = Counter(_role(t) for t in texts)
        counts[idx] = kinds
        if kinds["phonetic"] >= max(3, len(texts) * 0.4):
            roles[idx] = "phonetic"
        elif kinds["unit_marker"] >= max(3, len(texts) * 0.4):
            roles[idx] = "unit_marker"
        elif kinds["gloss"] >= max(3, len(texts) * 0.4):
            roles[idx] = "gloss"
        else:
            roles[idx] = "headword"
    if "phonetic" not in roles.values():
        return None
    phon_cols = [i for i, r in roles.items() if r == "phonetic"]
    phon_col = min(phon_cols)
    # the headword column: the column left of the phonetic one that
    # holds the most headword-like cells
    candidates = [
        (counts[i]["headword"], i)
        for i, r in roles.items()
        if r == "headword" and i < phon_col
    ]
    if not candidates:
        return None
    hw_col = max(candidates)[1]
    out: list[str] = []
    for b in blocks:
        if not _rect(b):
            continue
        if _col_of(columns, _center_x(b)) != hw_col:
            continue
        text = (b.get("normalized_text") or "").strip()
        if text:
            out.append(text)
    return out


def main() -> int:
    total_headwords = 0
    total_published = 0
    per_page: list[str] = []
    for d in sorted((ROOT / "data" / "datasets").iterdir()):
        if not (d / "dataset.json").is_file():
            continue
        dj, blocks, _ = load_dataset(d)
        by_page: dict[int, list[dict]] = collections.defaultdict(list)
        for b in blocks:
            by_page[int(b.get("page_number") or 0)].append(b)
        # the ground truth: the headwords of every glossary table
        truth: dict[int, list[str]] = {}
        for page_no, pblocks in by_page.items():
            hw = glossary_headwords(pblocks)
            if hw:
                truth[page_no] = hw
        if not truth:
            continue
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(buf):
            result = run_pipeline(
                blocks,
                pdf_filename=dj.get("source_filename"),
                total_pages=int(dj.get("total_pages") or 0) or None,
            )
        g = result["graph"]
        published: dict[int, list[str]] = collections.defaultdict(list)
        for inst, cls in g.subject_objects(RDF.type):
            if str(cls) != EX + "VocabularyItem":
                continue
            labels = [str(o) for o in g.objects(inst, URIRef(EX + "labelEn"))]
            pages = [str(o) for o in g.objects(inst, URIRef(EX + "sourcePage"))]
            page_no = None
            for uri in pages:
                tail = uri.rsplit(":", 1)[-1]
                if tail.isdigit():
                    page_no = int(tail)
            published[page_no].append(labels[0] if labels else "")
        for page_no, hw in sorted(truth.items()):
            got = published.get(page_no, [])
            total_headwords += len(hw)
            total_published += len(got)
            missing = [h for h in hw if h not in got]
            per_page.append(
                f"{d.name} p{page_no}: headwords={len(hw)} published={len(got)} "
                f"missing={len(missing)}"
            )
            if missing:
                per_page.append(f"    missing: {missing[:20]}")
    print("=== glossary tables of the corpus ===")
    for line in per_page:
        print(f"  {line}")
    print()
    print(f"headwords in the glossary tables : {total_headwords}")
    print(f"VocabularyItem published there   : {total_published}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
