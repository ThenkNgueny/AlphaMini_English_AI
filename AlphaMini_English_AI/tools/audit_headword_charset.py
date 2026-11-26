"""Measure how a strict headword charset would change the vocabulary set.

The published graph carries VocabularyItem labels that are not
headwords: table-of-contents cells ("BOOK MAP"), exercise option
labels ("a.blue"), OCR debris ("r__nning", "19S5002"), bare numbers
("15") and Vietnamese prose ("Các tác gi").

This script measures what a charset rule would accept and reject, so
the rule is chosen from the data instead of from a guess.  It also
reports the labels that would be REJECTED but are genuine headwords, so
the cost of the rule is visible.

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

EX = "https://alphamini.edu.vn/ontology#"

#: A headword: letters, spaces, apostrophes and hyphens only.
RE_STRICT = re.compile(r"^[A-Za-z][A-Za-z'’-]*(\s+[A-Za-z][A-Za-z'’-]*){0,4}$")
#: A headword that also carries a digit is suspicious ("19S5002", "S5002").
RE_HAS_DIGIT = re.compile(r"\d")
#: A headword carrying a stray punctuation mark ("Bye,__", "bananas,").
RE_HAS_PUNCT = re.compile(r"[^A-Za-z'’\-\s]")


def main() -> int:
    datasets_root = ROOT / "data" / "datasets"
    labels: list[str] = []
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
        for inst, cls in g.subject_objects(RDF.type):
            if str(cls) != EX + "VocabularyItem":
                continue
            ls = [str(o) for o in g.objects(inst, URIRef(EX + "labelEn"))]
            labels.append(ls[0] if ls else "")

    strict_ok = [l for l in labels if RE_STRICT.match(l)]
    strict_bad = [l for l in labels if not RE_STRICT.match(l)]

    print("=" * 78)
    print("HEADWORD CHARSET MEASUREMENT")
    print("=" * 78)
    print(f"published VocabularyItem labels : {len(labels)}")
    print(f"accepted by strict charset      : {len(strict_ok)}")
    print(f"rejected by strict charset      : {len(strict_bad)}")
    print()
    print("=== REJECTED (would leave the graph) ===")
    buckets: dict[str, list[str]] = collections.defaultdict(list)
    for l in strict_bad:
        if any(ord(c) > 127 for c in l):
            buckets["non_english"].append(l)
        elif RE_HAS_DIGIT.search(l):
            buckets["has_digit"].append(l)
        elif RE_HAS_PUNCT.search(l):
            buckets["stray_punctuation"].append(l)
        else:
            buckets["other"].append(l)
    for kind, rows in sorted(buckets.items(), key=lambda kv: -len(kv[1])):
        print(f"  {kind}: {len(rows)}")
        for l in rows[:30]:
            print(f"      {l!r}")
    print()
    print("=== ACCEPTED sample ===")
    for l in strict_ok[:40]:
        print(f"      {l!r}")
    print()
    # the cost: are there genuine headwords in the rejected set?
    genuine = [
        l
        for l in strict_bad
        if not RE_HAS_DIGIT.search(l)
        and not RE_HAS_PUNCT.search(l)
        and all(ord(c) < 128 for c in l)
    ]
    print(f"=== rejected but look like plain words ({len(genuine)}) ===")
    for l in genuine[:40]:
        print(f"      {l!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
