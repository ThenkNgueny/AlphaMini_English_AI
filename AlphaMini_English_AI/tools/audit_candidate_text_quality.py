"""Quality audit of the Dataset 2 candidate graph (read-only).

Answers the question "is this candidate worth publishing?" by reporting the
text quality, the hierarchy coverage and the provenance coverage of the
graph the pipeline would produce from the current Dataset.  Never uploads and
never mutates a named graph.

Usage:
    .venv/Scripts/python.exe tools/audit_candidate_text_quality.py
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rdflib import URIRef  # noqa: E402
from rdflib.namespace import RDF  # noqa: E402

from src.kb.catalogue_order import fetch_unit_order_in_book  # noqa: E402
from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.kb.fuseki_client import FusekiClient  # noqa: E402
from src.kb.sync_service import _build_graph  # noqa: E402

EX = "https://alphamini.edu.vn/ontology#"

#: characters that only appear when UTF-8 was decoded as a legacy codepage
MOJIBAKE = set("\ufffd\u00c3\u00c2\u00e2\u00b0\u00b9\u0093\u0094\u0080")


def mojibake_hits(text: str) -> int:
    return sum(1 for ch in text if ch in MOJIBAKE)


def audit(ds: str) -> dict:
    d = ROOT / "data" / "datasets" / ds
    data, blocks, rep = load_dataset(d)
    fc = FusekiClient()
    catalogue_order = fetch_unit_order_in_book(fc)
    cand = _build_graph(
        blocks,
        run_shacl=True,
        pdf_label=None,
        pdf_filename=str(data.get("source_filename") or ""),
        catalogue_order=catalogue_order,
    )
    g = cand.get("graph") or []
    shacl = cand.get("shacl_report") or {}

    labels = [str(o) for s, o in g.subject_objects(URIRef(EX + "labelEn"))]
    bad = [(str(s).rsplit("/", 1)[-1], str(o)) for s, o in
           g.subject_objects(URIRef(EX + "labelEn")) if mojibake_hits(str(o))]

    types = Counter(str(o) for o in g.objects(None, RDF.type))
    return {
        "ds": ds,
        "blocks": len(blocks),
        "content_types": rep.content_type_counts,
        "triples": len(g),
        "shacl_conforms": shacl.get("conforms"),
        "shacl_violations": shacl.get("violation_count"),
        "types": dict(types),
        "labels": len(labels),
        "mojibake_labels": bad,
        "hierarchy": {
            p: len(list(g.subject_objects(URIRef(EX + p))))
            for p in ("partOfBook", "partOfUnit", "partOfGrade", "hasUnit",
                      "hasLesson", "hasVocabulary", "orderInBook", "orderInUnit")
        },
        "provenance": {
            p: len(list(g.subject_objects(URIRef(EX + p))))
            for p in ("sourcePage", "derivedFromBlock", "sourceBlock",
                      "appearsOnPage", "partOfPage")
        },
    }


for ds in ("ds-16c56ba97ee9c2a2",):
    a = audit(ds)
    print(f"================ {ds} ================")
    print(f"  blocks            : {a['blocks']}")
    print(f"  content types     : {a['content_types']}")
    print(f"  triples           : {a['triples']}")
    print(f"  SHACL             : conforms={a['shacl_conforms']} "
          f"violations={a['shacl_violations']}")
    print(f"  typed nodes       : {a['types']}")
    print(f"  labelEn values    : {a['labels']}")
    print(f"  mojibake labels   : {len(a['mojibake_labels'])}")
    for s, t in a["mojibake_labels"][:5]:
        print(f"      {s}: {t[:80]!r}")
    print(f"  hierarchy         : "
          f"{ {k: v for k, v in a['hierarchy'].items() if v} or 'NONE'}")
    print(f"  provenance        : "
          f"{ {k: v for k, v in a['provenance'].items() if v} }")
    print()
