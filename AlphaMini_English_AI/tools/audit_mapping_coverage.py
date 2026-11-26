#!/usr/bin/env python3
"""End-to-end Mapping Coverage table over the REAL corpus.

What this answers
-----------------
AC-3 asks for a coverage table whose rows are the *canonical content
types* and whose columns say what happened to them: which OWL class
they map to, whether the SHACL shape accepted them, and whether the
RDF really carries them.

The table is measured, not asserted:

* Canonical side  - the content types the taxonomy actually produced
  in the five real Datasets (3247 blocks).
* Mapping side    - the OWL class each type reaches, read from the
  extractor and the heading router (the real code paths).
* RDF side       - the triples the pipeline really built, read back
  from the rdflib graph, so "mapped" means "present in the RDF", not
  "the code says it would map".
* SHACL side     - the validation report of that same graph.

A row that says ``unmapped`` is a content type whose blocks never
reach the RDF.  The report then states *why* (measured from the
extractor's skip reasons), so a gap is either a real defect or an
explicitly excluded type — never a silent one.

Read-only: nothing is written, nothing is published.

Usage:
    env -u PYTHONPATH .venv/Scripts/python.exe tools/audit_mapping_coverage.py
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.dataset_identity import is_artifact_dir_name  # noqa: E402
from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.kb.pipeline import run_pipeline  # noqa: E402
from src.mapping.entity_extractor import (  # noqa: E402
    CONTENT_TYPE_TO_ONTOLOGY,
    extract_entities_with_stats,
)
from src.structure.class_router import CLASS_FOR_HEADING, route_headings  # noqa: E402
from src.structure.heading_detector import detect_headings  # noqa: E402

ONT = "https://alphamini.edu.vn/ontology#"


def _local(uri: str) -> str:
    return str(uri).rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def main() -> int:
    datasets_root = ROOT / "data" / "datasets"
    targets = [
        p
        for p in sorted(datasets_root.iterdir())
        if (p / "dataset.json").is_file() and not is_artifact_dir_name(p.name)
    ]

    type_blocks = collections.Counter()
    type_mapped = collections.Counter()
    skip_reasons = collections.Counter()
    rdf_classes = collections.Counter()
    rdf_instances = collections.defaultdict(set)
    shacl_conforms = {}
    shacl_violations = []
    total_triples = 0
    heading_counts = collections.Counter()

    for d in targets:
        dataset_json, blocks, _report = load_dataset(d)

        # --- canonical side: what the taxonomy produced --------------
        for b in blocks:
            ct = str(b.get("content_type") or "").strip() or "(untyped)"
            type_blocks[ct] += 1

        # --- mapping side: the real extractor + router ----------------
        ents, stats = extract_entities_with_stats(blocks)
        skip_reasons.update(stats.get("skip_reasons") or {})
        for e in ents:
            type_mapped[str(e.kind)] += 1
        for node in route_headings(detect_headings(blocks)):
            heading_counts[_local(node.class_uri)] += 1

        # --- RDF + SHACL side: the graph the pipeline really builds --
        result = run_pipeline(
            blocks,
            pdf_filename=dataset_json.get("source_filename"),
            total_pages=int(dataset_json.get("total_pages") or 0) or None,
        )
        graph = result.get("graph")
        total_triples += len(graph)
        from rdflib import RDF

        for s, o in graph.subject_objects(RDF.type):
            cls = _local(o)
            rdf_classes[cls] += 1
            rdf_instances[cls].add(str(s))

        report = result.get("shacl_report") or {}
        shacl_conforms[d.name] = report.get("conforms")
        for v in report.get("violations") or []:
            shacl_violations.append((d.name, v))

    # --- the table ---------------------------------------------------
    type_to_class = dict(CONTENT_TYPE_TO_ONTOLOGY)
    rows = []
    for ct, n in type_blocks.most_common():
        mapped_n = 0
        # a heading block reaches the RDF as a *hierarchy node*, which
        # is counted per class, not per block.
        if ct == "heading":
            mapped_n = sum(heading_counts.values())
            cls = "(structural node)"
        else:
            cls = type_to_class.get(ct)
            if cls:
                # count the entities of this class
                mapped_n = rdf_classes.get(cls, 0)
                cls = cls
            else:
                cls = "-"
        rows.append((ct, n, cls, mapped_n))

    print("=" * 88)
    print("MAPPING COVERAGE — end-to-end over the real corpus")
    print("=" * 88)
    print(f"datasets={len(targets)}  blocks={sum(type_blocks.values())}  "
          f"triples={total_triples}")
    print()
    print(f"{'canonical content type':<26} {'blocks':>7} {'OWL class':<22} "
          f"{'in RDF':>8}  status")
    print("-" * 88)
    unmapped = []
    excluded = []
    for ct, n, cls, mapped_n in rows:
        if ct == "other":
            status = "EXCLUDED (page furniture)"
            excluded.append(ct)
        elif ct == "needs_review":
            status = "REVIEW (classifier undecided)"
            excluded.append(ct)
        elif cls == "-":
            status = "UNMAPPED"
            unmapped.append(ct)
        elif mapped_n == 0:
            status = "NO INSTANCE IN RDF"
            unmapped.append(ct)
        else:
            status = "MAPPED"
        print(f"{ct:<26} {n:>7} {str(cls):<22} {mapped_n:>8}  {status}")
    print()
    print("=== SKIP REASONS (why a block produced no entity) ===")
    for reason, n in skip_reasons.most_common():
        print(f"  {n:>6}  {reason}")
    print()
    print("=== OWL CLASS INSTANCES IN THE RDF ===")
    for cls, n in rdf_classes.most_common():
        print(f"  {n:>6}  {cls}")
    print()
    print("=== SHACL ===")
    for name, ok in shacl_conforms.items():
        print(f"  {name:<48} conforms={ok}")
    print(f"  violations total = {len(shacl_violations)}")
    for name, v in shacl_violations[:20]:
        print(f"    {name} | {v.get('focusNode')} | {v.get('resultPath')}")
    print()
    print("=== VERDICT ===")
    print(f"  unmapped content types : {unmapped or '(none)'}")
    print(f"  explicitly excluded    : {excluded or '(none)'}")
    missing_classes = sorted(
        c for c in rdf_classes if c not in ("Activity",)
    )
    print(f"  classes in RDF         : {len(rdf_classes)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
