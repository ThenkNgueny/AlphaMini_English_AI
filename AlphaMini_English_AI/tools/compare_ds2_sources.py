"""Compare the Dataset 2 candidate from dataset.json against canonical.json.

Dataset 2 stores two payloads that disagree:

* ``data/datasets/ds-16c56ba97ee9c2a2/dataset.json`` — legacy v1.0 records
  (four keys, no ``content_type``, no layout, no provenance) for 12 pages;
* ``data/canonical/s-16c56.../canonical.json`` — v2.0 records (full
  provenance, clean text) for the pages that were materialised.

This probe builds the KB candidate from **both** payloads and reports which
one yields the better graph.  Read-only: it never writes and never uploads.

Usage:
    .venv/Scripts/python.exe tools/compare_ds2_sources.py
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rdflib import URIRef  # noqa: E402
from rdflib.namespace import RDF  # noqa: E402

from src.kb.catalogue_order import fetch_unit_order_in_book  # noqa: E402
from src.kb.fuseki_client import FusekiClient  # noqa: E402
from src.kb.sync_service import _build_graph  # noqa: E402

EX = "https://alphamini.edu.vn/ontology#"
MOJIBAKE = set("\ufffd\u00c3\u00c2\u00e2\u00b0\u00b9\u0093\u0094\u0080")

DS_DIR = ROOT / "data" / "datasets" / "ds-16c56ba97ee9c2a2"
CAN_DIR = ROOT / "data" / "canonical" / "s-16c56ba97ee9c2a2602a50f793865a0e"


def mojibake_hits(text: str) -> int:
    return sum(1 for ch in text if ch in MOJIBAKE)


def canonical_blocks() -> list[dict]:
    """Flatten canonical.json into the block shape the KB loader expects."""
    payload = json.loads((CAN_DIR / "canonical.json").read_text(encoding="utf-8"))
    blocks = payload.get("blocks") or []
    out: list[dict] = []
    for b in blocks:
        page = b.get("page_number")
        bid = b.get("block_id")
        text = b.get("normalized_text") or b.get("raw_text") or ""
        out.append({
            "block_id": bid,
            "page_number": page,
            "source_page": page,
            "text": text,
            "raw_text": b.get("raw_text") or text,
            "normalized_text": text,
            "block_type": b.get("block_type") or "TextBlock",
            "type": b.get("block_type") or "TextBlock",
            "document_id": b.get("document_id"),
            "layout": b.get("layout"),
            "provenance": b.get("provenance"),
            "parent_block_id": b.get("parent_block_id"),
        })
    return out


def legacy_blocks() -> list[dict]:
    payload = json.loads((DS_DIR / "dataset.json").read_text(encoding="utf-8"))
    out: list[dict] = []
    for page in payload.get("pages") or []:
        for b in page.get("blocks") or []:
            rec = dict(b)
            rec.setdefault("page_number", b.get("source_page"))
            out.append(rec)
    return out


def report(name: str, blocks: list[dict], catalogue_order) -> None:
    cand = _build_graph(
        blocks,
        run_shacl=True,
        pdf_label=None,
        pdf_filename="16c56ba97ee9c2a2602a50f793865a0ea3a5eda8d0fb991b840efc6cb0ba0a4c.pdf",
        catalogue_order=catalogue_order,
    )
    g = cand.get("graph") or []
    shacl = cand.get("shacl_report") or {}
    types = Counter(str(o).rsplit("#", 1)[-1] for o in g.objects(None, RDF.type))
    labels = [str(o) for _, o in g.subject_objects(URIRef(EX + "labelEn"))]
    bad = sum(1 for t in labels if mojibake_hits(t))
    hier = {p: len(list(g.subject_objects(URIRef(EX + p))))
            for p in ("partOfBook", "partOfUnit", "partOfGrade", "hasUnit",
                      "hasLesson", "hasVocabulary", "orderInBook", "orderInUnit")}
    prov = {p: len(list(g.subject_objects(URIRef(EX + p))))
            for p in ("sourcePage", "derivedFromBlock", "sourceBlock",
                      "appearsOnPage", "partOfPage")}

    print(f"=============== SOURCE: {name} ===============")
    print(f"  blocks            : {len(blocks)}")
    print(f"  triples           : {len(g)}")
    print(f"  SHACL             : conforms={shacl.get('conforms')} "
          f"violations={shacl.get('violation_count')}")
    print(f"  typed nodes       : {dict(types)}")
    print(f"  labelEn values    : {len(labels)}  mojibake={bad}")
    print(f"  hierarchy         : { {k: v for k, v in hier.items() if v} or 'NONE'}")
    print(f"  provenance        : { {k: v for k, v in prov.items() if v} }")
    print()


fc = FusekiClient()
catalogue_order = fetch_unit_order_in_book(fc)
report("dataset.json (legacy v1.0)", legacy_blocks(), catalogue_order)
report("canonical.json (v2.0)", canonical_blocks(), catalogue_order)
