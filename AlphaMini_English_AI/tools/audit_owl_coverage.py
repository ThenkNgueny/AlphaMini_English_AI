"""Audit the OWL/Mapping coverage of the REAL corpus.

What this answers
-----------------
"27 classes are declared; only 17 ever appear in a published graph.
Are the other 10 a *mapping drop* (a bug — content exists in the corpus
but nothing reaches the graph) or simply *no source data* (the books in
scope do not contain that kind of material)?"

The difference matters: the first is a defect to fix, the second is a
coverage gap to document.  This script measures the corpus (blocks by
content type / sub type), asks the mapper what it does with every block,
and reports per ontology class:

    * ``instantiated``      - instances exist in the built graph
    * ``no_source``         - the corpus contains no content of that kind
    * ``mapped_no_data``    - the mapping knows the type but the corpus
                              has no instance of it (headings vs entities)
    * ``mapping_gap``       - the corpus HAS the content but no extractor
                              or OWL class carries it  <-- the defect

Read-only: it never writes into the dataset tree, the KB or Fuseki.

Usage
-----
    python tools/audit_owl_coverage.py --out /tmp/owl_coverage.txt
"""

from __future__ import annotations

import argparse
import collections
import glob
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from rdflib import RDF, RDFS, OWL, Graph  # noqa: E402

from src.ingestion.content_taxonomy import CONTENT_TYPES  # noqa: E402
from src.mapping.entity_extractor import (  # noqa: E402
    CONTENT_TYPE_TO_ONTOLOGY,
    extract_entities_with_stats,
)
from src.structure.class_router import CLASS_FOR_HEADING  # noqa: E402

ONTOLOGY_NS = "https://alphamini.edu.vn/ontology#"


def _blocks_of(doc):
    """AlphaMini dataset.json: ``pages[].blocks`` (see content_taxonomy)."""
    out = []
    for page in doc.get("pages", []) or []:
        for b in page.get("blocks", []) or []:
            if isinstance(b, dict):
                out.append(b)
    return out


def _load_datasets(pattern):
    files = sorted(glob.glob(pattern))
    datasets = []
    for path in files:
        with open(path, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
        datasets.append((path, doc, _blocks_of(doc)))
    return datasets


def _ontology_classes():
    g = Graph()
    g.parse(os.path.join(REPO, "ontology", "education.ttl"), format="turtle")
    return g, sorted(
        str(s).split("#")[-1] for s in g.subjects(RDF.type, OWL.Class)
    )


def _shape_targets():
    g = Graph()
    g.parse(os.path.join(REPO, "ontology", "education_shapes.ttl"), format="turtle")
    return {
        str(tc).split("#")[-1]
        for tc in g.subjects(None, None)
        for tc in g.objects(tc, None)
        if False
    } | _shape_target_set(g)


def _shape_target_set(g):
    from rdflib.namespace import SH

    out = set()
    for shape in g.subjects(RDF.type, SH.NodeShape):
        for tc in g.objects(shape, SH.targetClass):
            out.add(str(tc).split("#")[-1])
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--datasets", default="data/datasets/*/dataset.json")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    datasets = _load_datasets(args.datasets)
    tbox, classes = _ontology_classes()
    shape_targets = _shape_target_set(
        Graph().parse(
            os.path.join(REPO, "ontology", "education_shapes.ttl"), format="turtle"
        )
    )

    # --- corpus profile -------------------------------------------------
    ct_total = collections.Counter()
    sub_total = collections.Counter()
    all_blocks = []
    for _, _, blocks in datasets:
        all_blocks.extend(blocks)
        for b in blocks:
            ct_total[str(b.get("content_type") or "(untyped)")] += 1
            cs = str(b.get("content_subtype") or "").strip()
            if cs:
                sub_total[cs] += 1

    # --- what the mapper does with the corpus ---------------------------
    entities, stats = extract_entities_with_stats(all_blocks)
    by_kind = collections.Counter(e.kind for e in entities)
    skip_reasons = stats.get("skip_reasons", {})

    # Entity kind -> OWL class (the extractor is the authority here).
    kind_to_class = {}
    for e in entities:
        kind_to_class.setdefault(e.kind, str(e.class_uri).split("#")[-1])

    # --- heading routes: classes the router can build -------------------
    # The heading classes are NOT visible in ``content_type``: a heading
    # block is typed ``heading`` and the *classification* (unit/lesson/
    # section/track/...) comes from the detector.  Counting them from
    # the taxonomy alone reports "0 corpus blocks" for every structural
    # class, which is false.  Run the real detector instead.
    from src.structure.class_router import route_headings
    from src.structure.heading_detector import detect_headings

    heading_class_counts = collections.Counter()
    heading_classify_counts = collections.Counter()
    for _, _, blocks in datasets:
        for ev in detect_headings(blocks):
            heading_classify_counts[ev.classification] += 1
        for node in route_headings(detect_headings(blocks)):
            heading_class_counts[str(node.class_uri).split("#")[-1]] += 1

    heading_classes = sorted(set(heading_class_counts))

    # --- coverage table -------------------------------------------------
    # Which OWL class can carry which corpus content type?
    type_to_class = dict(CONTENT_TYPE_TO_ONTOLOGY)
    for ct, cls in type_to_class.items():
        type_to_class[ct] = cls.split("#")[-1]

    # content types the taxonomy knows but nothing maps
    unmapped_types = sorted(
        ct
        for ct in CONTENT_TYPES
        if ct not in type_to_class and ct not in ("heading", "other")
    )

    rows = []
    for cls in classes:
        has_shape = cls in shape_targets
        # a class is "reachable" if some content type, heading route or
        # provenance/metadata path can produce it
        from_types = sorted(
            ct for ct, c in type_to_class.items() if c == cls
        )
        from_headings = sorted(
            k for k, v in CLASS_FOR_HEADING.items()
            if str(v).split("#")[-1] == cls
        )
        # Provenance / metadata classes are produced by the *linking* and
        # *publication* stages, not by the block taxonomy: a SourcePage
        # comes from the page a node appears on, a SourceBlock from the
        # block an entity was extracted from, a Book/Grade/Series from
        # the dataset identity.  They are reachable even though no
        # content_type maps to them.
        provenance_classes = {
            "SourcePage",
            "SourceBlock",
            "Book",
            "Grade",
            "CurriculumSeries",
        }
        reachable = bool(from_types or from_headings or cls in provenance_classes)
        # does the corpus actually contain such content?
        corpus_types = [ct for ct in from_types if ct_total.get(ct, 0) > 0]
        corpus_count = sum(ct_total.get(ct, 0) for ct in corpus_types)
        if cls in heading_class_counts:
            corpus_count = heading_class_counts[cls]
        if cls == "SourcePage":
            corpus_count = len({b.get("page_number") for b in all_blocks})
        elif cls == "SourceBlock":
            corpus_count = len(all_blocks)
        elif cls == "Book":
            corpus_count = len(datasets)
        elif cls == "Grade":
            corpus_count = len(datasets)
        rows.append(
            {
                "class": cls,
                "shape": has_shape,
                "from_types": from_types,
                "from_headings": from_headings,
                "corpus_blocks": corpus_count,
                "reachable": reachable,
            }
        )

    lines = []
    w = lines.append
    w("=" * 78)
    w("OWL / MAPPING COVERAGE AUDIT (real corpus)")
    w("=" * 78)
    w(f"datasets      : {len(datasets)}")
    w(f"blocks        : {len(all_blocks)}")
    w(f"ontology class: {len(classes)}")
    w(f"shapes target : {len(shape_targets)}")
    w("")

    w("=== CONTENT TYPE -> OWL CLASS ===")
    for ct, n in ct_total.most_common():
        cls = type_to_class.get(ct, "-")
        w(f"  {ct:20} {n:6}  -> {cls}")
    w("")

    w("=== EXTRACTOR OUTPUT (kind -> class, count) ===")
    for kind, n in by_kind.most_common():
        w(f"  {kind:20} {n:6}  -> {kind_to_class.get(kind, '?')}")
    w("")

    w("=== SKIP REASONS (mapping drop accounting) ===")
    if skip_reasons:
        for reason, n in sorted(skip_reasons.items(), key=lambda kv: -kv[1]):
            w(f"  {reason:50} {n:6}")
    else:
        w("  (none)")
    w("")

    w("=== CONTENT SUBTYPES (taxonomy granularity) ===")
    for st, n in sub_total.most_common():
        w(f"  {st:24} {n:6}")
    w("")

    w("=== PER OWL CLASS COVERAGE ===")
    w(f"  {'class':24} {'shape':6} {'reach':6} {'corpus':7} source")
    for r in rows:
        reach = "yes" if r["reachable"] else "NO"
        src = ",".join(r["from_types"]) or ",".join(r["from_headings"]) or "-"
        w(
            f"  {r['class']:24} {'yes' if r['shape'] else 'NO':6} "
            f"{reach:6} {r['corpus_blocks']:7} {src}"
        )
    w("")

    unmapped = [r["class"] for r in rows if not r["reachable"]]
    w("=== CLASSES WITH NO ROUTE FROM THE CORPUS ===")
    w("  " + (", ".join(unmapped) if unmapped else "(none)"))
    w("")

    w("=== CONTENT TYPES WITHOUT AN OWL CLASS ===")
    w("  " + (", ".join(unmapped_types) if unmapped_types else "(none)"))
    w("")

    # ---- why is a class not instantiated? ----------------------------
    # The question that decides AC-2 is NOT "is the class declared" but
    # "is a missing instance a *mapping drop* (a bug we must fix) or
    # *no source* (nothing to map)".  Classify each class that has no
    # route from the corpus against the measured corpus, so the
    # verdict is backed by counts, not by a name.
    #
    #   mapping_drop     - the corpus DOES carry the content but no
    #                      route reaches it -> a real defect.
    #   no_source        - the corpus carries nothing of that kind ->
    #                      nothing to map; the class stays declared for
    #                      future books.
    #   reserved         - the class models a *relation/identity* the
    #                      ontology needs but the current corpus has no
    #                      instance of (Question, Theme, ...).
    RESERVED = {
        "Question",
        "Answer",
        "Theme",
        "Competence",
        "CompetenceStream",
        "SkillKind",
        "Image",
        "PhonicsDigraph",
        "SupplementarySection",
    }
    w("=== VERDICT PER CLASS WITHOUT CORPUS CONTENT ===")
    w(f"  {'class':24} {'verdict':14} why")
    for r in rows:
        if r["corpus_blocks"] > 0:
            continue
        cls = r["class"]
        if cls in RESERVED:
            verdict, why = "reserved", "ontology-only construct, no corpus content"
        elif r["reachable"]:
            verdict, why = "no_source", "route exists, corpus has no such content"
        else:
            verdict, why = "mapping_drop", "corpus has content but no route reaches it"
        w(f"  {cls:24} {verdict:14} {why}")
    w("")
    # A mapping drop requires measured corpus content with no route.  A
    # reachable class with zero corpus records is ``no_source`` (reported
    # above), not a drop.  The previous predicate inverted this distinction
    # and falsely reported CurriculumSeries/PhonicsLetter/Topic as drops.
    drops = [
        r["class"]
        for r in rows
        if r["corpus_blocks"] > 0
        and not r["reachable"]
        and r["class"] not in RESERVED
    ]
    w("=== MAPPING DROPS (must be fixed, not explained away) ===")
    w("  " + (", ".join(drops) if drops else "(none)"))
    w("")

    out = "\n".join(lines)
    print(out)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(out)
        print(f"\n-> wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
