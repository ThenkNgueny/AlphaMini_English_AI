"""Map every published VocabularyItem label back to its source blocks.

The label alone does not say *why* it is wrong: the same text can come
from a word-list cell (a real headword) or from a table-of-contents
cell (a column header).  This script prints, per defective label, the
source blocks that produced it, with their page, content type, content
subtype and the evidence the taxonomy recorded.

The output is the evidence a fix must be designed against.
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

from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.kb.pipeline import run_pipeline  # noqa: E402
from src.structure.layout_index import index_page_numbers  # noqa: E402

EX = "https://alphamini.edu.vn/ontology#"


def main() -> int:
    datasets_root = ROOT / "data" / "datasets"
    by_label: dict[str, list[dict]] = collections.defaultdict(list)
    label_pages: dict[str, set[int]] = collections.defaultdict(set)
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
        for inst, cls in g.subject_objects(RDF.type):
            if str(cls) != EX + "VocabularyItem":
                continue
            ls = [str(o) for o in g.objects(inst, URIRef(EX + "labelEn"))]
            label = ls[0] if ls else ""
            for b in blocks:
                if (b.get("normalized_text") or "").strip() == label:
                    by_label[label].append(b)
                    label_pages[label].add(int(b.get("page_number") or 0))

    print("=" * 100)
    print("PUBLISHED VOCABULARY LABEL -> SOURCE BLOCK EVIDENCE")
    print("=" * 100)
    kinds = collections.Counter()
    for label, blocks in sorted(by_label.items()):
        sig = sorted(
            {
                (
                    b.get("content_type"),
                    b.get("content_subtype"),
                    tuple(b.get("evidence") or []),
                )
                for b in blocks
            }
        )
        for s in sig:
            kinds[s] += 1
    print("=== distinct (content_type, content_subtype, evidence) signatures ===")
    for sig, n in kinds.most_common():
        print(f"  {n:4}  {sig}")
    print()

    print("=== per-label evidence (first 70) ===")
    for label, blocks in list(sorted(by_label.items()))[:70]:
        sig = sorted(
            {
                (
                    b.get("content_type"),
                    b.get("content_subtype"),
                    tuple(b.get("evidence") or []),
                )
                for b in blocks
            }
        )
        print(f"  {label!r:36} pages={sorted(label_pages[label])}")
        for s in sig:
            print(f"        {s}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
