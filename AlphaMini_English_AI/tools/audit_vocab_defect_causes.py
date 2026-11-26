"""Classify the defective VocabularyItem labels by their real cause.

The published graph carries VocabularyItem instances whose label is not
a headword ("BOOK MAP", "In the bedroom", "a.blue", "15").  This
script attributes each one to a *cause* so the fix is chosen by
evidence rather than by guesswork.

Causes measured here:

  toc_cell          - the block sits on a table-of-contents page (the
                     page the heading detector already excludes)
  heading_part      - the block was consumed by a heading (the unit
                      banner "Unit 4 In the bedroom" joins three blocks)
  option_label      - "a.blue" / "2.a" - an exercise option
  sentence_marker   - "1.My school bag is" - an exercise item
  non_english       - the label carries Vietnamese diacritics
  ocr_garbage       - a label that is not a word at all
  digit             - a bare number

Read-only.
"""
from __future__ import annotations

import collections
import contextlib
import io
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rdflib import RDF, URIRef  # noqa: E402

from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.kb.pipeline import run_pipeline  # noqa: E402
from src.structure.heading_detector import detect_headings  # noqa: E402
from src.structure.layout_index import index_page_numbers  # noqa: E402

EX = "https://alphamini.edu.vn/ontology#"

RE_VIETNAMESE = re.compile(
    r"[àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđĐ]"
)
RE_OPTION = re.compile(r"^\s*\(?[a-dA-D1-9][.)]\s*\S")
RE_DIGIT = re.compile(r"^\s*\d{1,4}\s*$")
RE_SENTENCE = re.compile(r"^\s*\d{1,2}[.)]?\s*\S+\s+\S+.*\b(is|are|am|the|a|my)\b", re.IGNORECASE)
RE_WORDLIKE = re.compile(r"^[A-Za-z][A-Za-z'’-]*(\s+[A-Za-z][A-Za-z'’-]*){0,3}$")


def main() -> int:
    datasets_root = ROOT / "data" / "datasets"
    causes: dict[str, list[tuple[str, str, int]]] = collections.defaultdict(list)
    total = 0
    fine = 0
    for d in sorted(datasets_root.iterdir()):
        if not (d / "dataset.json").is_file():
            continue
        dj, blocks, _ = load_dataset(d)
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(buf):
            result = run_pipeline(
                blocks,
                pdf_filename=dj.get("source_filename"),
                total_pages=int(dj.get("total_pages") or 0) or None,
            )
        g = result["graph"]

        index_pages = index_page_numbers(blocks)
        # blocks consumed by a heading
        heading_pages_ro = {(e.page_number, e.reading_order) for e in detect_headings(blocks)}
        by_label_page = {}
        for b in blocks:
            t = (b.get("normalized_text") or "").strip()
            if t:
                by_label_page.setdefault(t, []).append(b)

        for inst, cls in g.subject_objects(RDF.type):
            if str(cls) != EX + "VocabularyItem":
                continue
            total += 1
            labels = [str(o) for o in g.objects(inst, URIRef(EX + "labelEn"))]
            label = labels[0] if labels else ""
            src = by_label_page.get(label) or []
            page = src[0].get("page_number") if src else None

            cause = None
            if page in index_pages:
                cause = "toc_cell"
            elif any((b.get("page_number"), b.get("reading_order")) in heading_pages_ro for b in src):
                cause = "heading_part"
            elif RE_DIGIT.match(label):
                cause = "digit"
            elif RE_OPTION.match(label):
                cause = "option_label"
            elif RE_VIETNAMESE.search(label):
                cause = "non_english"
            elif RE_SENTENCE.match(label):
                cause = "sentence_marker"
            elif not RE_WORDLIKE.match(label):
                cause = "ocr_garbage"
            if cause:
                causes[cause].append((d.name, label, page))
            else:
                fine += 1

    print("=" * 78)
    print("DEFECTIVE VOCABULARY LABELS — cause attribution")
    print("=" * 78)
    print(f"published VocabularyItem : {total}")
    print(f"well-formed headwords    : {fine}")
    print(f"defective                : {total - fine}")
    print()
    for cause, rows in sorted(causes.items(), key=lambda kv: -len(kv[1])):
        print(f"=== {cause}: {len(rows)}")
        for name, label, page in rows[:18]:
            print(f"    {name[:22]:<22} p{page} {label!r}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
