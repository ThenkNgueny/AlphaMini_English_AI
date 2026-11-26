"""Do the published VocabularyItem instances really are vocabulary?

A block typed ``vocabulary`` by the taxonomy that the extractor cannot
read as a headword (an option label "2.a", an item marker "1. It's",
a structural label "Fun time 1") is reported as a skip reason.  The
question this script answers is the one that decides whether that is
only *accounting noise* or a real data-quality defect:

    does the published graph contain VocabularyItem instances whose
    label is not a vocabulary entry?

Read-only: builds the graphs in memory, publishes nothing.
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
RES = "https://alphamini.edu.vn/resource/"

#: A label that is obviously not a headword.
RE_OPTION_LABEL = re.compile(r"^\s*\d{1,2}\s*[.)]\s*[a-zA-Z]\s*$")
RE_ITEM_MARKER = re.compile(r"^\s*\d{1,2}\s*[.)]\s+\S")
RE_STRUCTURAL = re.compile(
    r"^\s*(unit|lesson|track|review|fun\s*time|project|wordlist|glossary)\b",
    re.IGNORECASE,
)
RE_SINGLE_LETTER = re.compile(r"^\s*[A-Za-z]\s*$")
RE_DIGIT = re.compile(r"^\s*\d+\s*$")


def classify_label(label: str) -> str | None:
    """Return the defect class of a label, or ``None`` when it is fine."""
    if RE_OPTION_LABEL.match(label):
        return "option_label"
    if RE_ITEM_MARKER.match(label):
        return "item_marker"
    if RE_STRUCTURAL.match(label):
        return "structural_label"
    if RE_SINGLE_LETTER.match(label):
        return "single_letter"
    if RE_DIGIT.match(label):
        return "digit_only"
    if len(label) > 60:
        return "too_long"
    return None


def main() -> int:
    datasets_root = ROOT / "data" / "datasets"
    defects: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
    labels_seen = collections.Counter()
    total_vocab = 0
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
            total_vocab += 1
            labels = [str(o) for o in g.objects(inst, URIRef(EX + "labelEn"))]
            label = labels[0] if labels else ""
            labels_seen[label] += 1
            defect = classify_label(label)
            if defect:
                defects[defect].append((d.name, label))
    print("=" * 78)
    print("VOCABULARY ITEM QUALITY — the published instances")
    print("=" * 78)
    print(f"VocabularyItem instances: {total_vocab}")
    print(f"distinct labels        : {len(labels_seen)}")
    print()
    if not defects:
        print("no defective label found — every instance carries a headword")
    else:
        for kind, rows in sorted(defects.items(), key=lambda kv: -len(kv[1])):
            print(f"=== {kind}: {len(rows)} instance(s)")
            for name, label in rows[:25]:
                print(f"    {name[:24]:<24} {label!r}")
            print()
    print("=== 20 most frequent labels ===")
    for label, n in labels_seen.most_common(20):
        print(f"  {n:4}  {label!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
