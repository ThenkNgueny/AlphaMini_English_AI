"""Show the SHACL violations of the Dataset 2 candidate built from canonical.json.

The canonical payload of Dataset 2 is v2.0 (full provenance, clean text) but
the KB candidate built from it fails the SHACL gate, while the candidate
built from the legacy ``dataset.json`` conforms.  This probe prints the
violation messages so the reason is a fact and not a guess.  Read-only.

Usage:
    .venv/Scripts/python.exe tools/probe_ds2_shacl_violations.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rdflib import URIRef  # noqa: E402
from rdflib.namespace import RDF  # noqa: E402

from src.kb.catalogue_order import fetch_unit_order_in_book  # noqa: E402
from src.kb.fuseki_client import FusekiClient  # noqa: E402
from src.kb.sync_service import _build_graph  # noqa: E402

EX = "https://alphamini.edu.vn/ontology#"
CAN_DIR = ROOT / "data" / "canonical" / "s-16c56ba97ee9c2a2602a50f793865a0e"


def canonical_blocks() -> list[dict]:
    payload = json.loads((CAN_DIR / "canonical.json").read_text(encoding="utf-8"))
    out: list[dict] = []
    for b in payload.get("blocks") or []:
        page = b.get("page_number")
        text = b.get("normalized_text") or b.get("raw_text") or ""
        out.append({
            "block_id": b.get("block_id"),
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
            "content_type": b.get("content_type"),
            "region": b.get("region"),
        })
    return out


fc = FusekiClient()
catalogue_order = fetch_unit_order_in_book(fc)
blocks = canonical_blocks()
print(f"canonical blocks = {len(blocks)}")

cand = _build_graph(
    blocks,
    run_shacl=True,
    pdf_label=None,
    pdf_filename="16c56ba97ee9c2a2602a50f793865a0ea3a5eda8d0fb991b840efc6cb0ba0a4c.pdf",
    catalogue_order=catalogue_order,
)
g = cand.get("graph") or []
shacl = cand.get("shacl_report") or {}
print(f"triples={len(g)} conforms={shacl.get('conforms')} "
      f"violations={shacl.get('violation_count')}\n")

print("=== typed nodes ===")
from collections import Counter  # noqa: E402

for t, n in Counter(str(o).rsplit("#", 1)[-1] for o in g.objects(None, RDF.type)).most_common():
    print(f"  {n:>4}  {t}")

print("\n=== the Track nodes and what they carry ===")
for s in sorted(g.subjects(RDF.type, URIRef(EX + "Track")), key=str):
    props = sorted(str(p).rsplit("#", 1)[-1] for p in g.predicates(s, None))
    print(f"  {str(s).rsplit('/', 1)[-1]}")
    print(f"      labelEn   = {[str(o) for s2, o in g.subject_objects(URIRef(EX + 'labelEn')) if s2 == s]}")
    print(f"      props     = {props}")

print("\n=== SHACL report text (violations) ===")
report = shacl.get("report_text") or ""
print(report[:6000])
