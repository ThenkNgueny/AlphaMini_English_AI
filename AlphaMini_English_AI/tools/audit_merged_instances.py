"""Inspect the merged activity instances in the real graph.

The heading detector gives several headings the same stable key when
they name the same activity ("Listen and repeat." appears in many
lessons).  The router merges them into ONE instance and resolves the
placement of the *group*, so the instance can end up with the parents
of one occurrence only — or with a parent that belongs to a different
lesson than another occurrence.

This script prints, per merged instance, the occurrences that were
merged and the parents the graph really carries.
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
from src.structure.class_router import route_headings_with_stats  # noqa: E402
from src.structure.heading_detector import detect_headings  # noqa: E402

EX = "https://alphamini.edu.vn/ontology#"
RES = "https://alphamini.edu.vn/resource/"


def main() -> int:
    datasets_root = ROOT / "data" / "datasets"
    for d in sorted(datasets_root.iterdir()):
        if not (d / "dataset.json").is_file():
            continue
        dj, blocks, _ = load_dataset(d)
        events = detect_headings(blocks)
        pages = sorted({int(b.get("page_number", 0) or 0) for b in blocks})
        kept, stats = route_headings_with_stats(
            events, pages=pages, total_pages=int(dj.get("total_pages") or 0) or None
        )

        # which instance URIs carry more than one occurrence?
        occ = collections.defaultdict(list)
        for ev in events:
            occ[ev.stable_key].append(ev)
        merged = {k: v for k, v in occ.items() if len(v) > 1}
        if not merged:
            continue

        buf = io.StringIO()
        with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(buf):
            result = run_pipeline(
                blocks,
                pdf_filename=dj.get("source_filename"),
                total_pages=int(dj.get("total_pages") or 0) or None,
            )
        g = result["graph"]

        print(f"=== {d.name}: {len(merged)} merged instance(s)")
        for key, evs in sorted(merged.items()):
            inst = URIRef(RES + key)
            parents = sorted(
                str(o).rsplit("/", 1)[-1]
                for o in g.objects(inst, URIRef(EX + "partOfUnit"))
            )
            belongs = sorted(
                str(o).rsplit("/", 1)[-1]
                for o in g.objects(inst, URIRef(EX + "belongsTo"))
            )
            pages_txt = sorted({e.page_number for e in evs})
            print(f"  {key}  occurrences={len(evs)} pages={pages_txt}")
            print(f"     partOfUnit={parents}  belongsTo={belongs}")
            # what unit / lesson does each occurrence sit in?
            for e in evs:
                print(f"     - p{e.page_number} ro={e.reading_order} raw={e.raw_text!r}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
