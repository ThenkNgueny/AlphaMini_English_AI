"""Inspect the Dataset 2 candidate graph in memory (no publication).

Answers the question "is this candidate a valid publication?" by reporting
the hierarchy, the vocabulary coverage and the provenance of every node it
would contain.  Read-only: never uploads, never mutates a named graph.

Usage:
    .venv/Scripts/python.exe tools/inspect_candidate_ds2.py
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rdflib import Graph  # noqa: E402

from src.kb.catalogue_order import fetch_unit_order_in_book  # noqa: E402
from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.kb.fuseki_client import FusekiClient  # noqa: E402
from src.kb.sync_service import _build_graph  # noqa: E402

DS = "ds-16c56ba97ee9c2a2"
EX = "https://alphamini.edu.vn/ontology#"

fc = FusekiClient()
catalogue_order = fetch_unit_order_in_book(fc)

d = ROOT / "data" / "datasets" / DS
data, blocks, rep = load_dataset(d)
print(f"{DS}: blocks={len(blocks)} content_types={rep.content_type_counts}")

cand = _build_graph(
    blocks,
    run_shacl=True,
    pdf_label=None,
    pdf_filename=str(data.get("source_filename") or ""),
    catalogue_order=catalogue_order,
)
g: Graph = cand.get("graph") or []
shacl = cand.get("shacl_report") or {}
print(f"candidate triples = {len(g)}  SHACL conforms={shacl.get('conforms')} "
      f"violations={shacl.get('violation_count')}\n")

print("=== predicate histogram ===")
for p, n in Counter(str(p) for p in g.predicates()).most_common():
    print(f"  {n:>6}  {p}")

print("\n=== typed nodes ===")
from rdflib.namespace import RDF  # noqa: E402

types = Counter(str(o) for o in g.objects(None, RDF.type))
for t, n in types.most_common():
    print(f"  {n:>6}  {t}")

print("\n=== hierarchy ===")
for pred in ("partOfBook", "partOfUnit", "partOfGrade", "partOfCurriculum",
             "hasUnit", "hasLesson", "hasVocabulary", "orderInBook", "orderInUnit",
             "unitNumber", "bookNumber", "gradeNumber"):
    pairs = [(str(s).rsplit("/", 1)[-1], str(o).rsplit("/", 1)[-1])
             for s, o in g.subject_objects(__import__("rdflib").URIRef(EX + pred))]
    if pairs:
        print(f"  {pred} ({len(pairs)}):")
        for s, o in pairs[:8]:
            print(f"      {s} -> {o}")

print("\n=== vocabulary coverage ===")
vocab = list(g.subjects(RDF.type, __import__("rdflib").URIRef(EX + "VocabularyItem")))
print(f"  VocabularyItem instances: {len(vocab)}")
for v in vocab[:10]:
    labels = [str(o) for o in g.objects(v, __import__("rdflib").URIRef(EX + "labelEn"))]
    print(f"      {str(v).rsplit('/', 1)[-1]}  labelEn={labels}")

print("\n=== provenance coverage ===")
for pred in ("sourcePage", "derivedFromBlock", "sourceBlock", "appearsOnPage", "partOfPage"):
    n = len(list(g.subject_objects(__import__("rdflib").URIRef(EX + pred))))
    print(f"  {pred}: {n}")
