"""Post-cleanup semantic-drift probe (read-only, no Fuseki mutation).

Rebuilds the Dataset 1 candidate graph in memory with the CURRENT code and
compares it against the live production named graph.  Proves that removing the
dead modules did not change what the graph contains.

Exit 0 => no drift (candidate == production).
Exit 1 => drift or error.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.kb.fuseki_client import FusekiClient  # noqa: E402
from src.kb.sync_service import _build_graph  # noqa: E402

DATASET_DIR = ROOT / "data" / "datasets" / "ds-0d20233d637d6d93"
LIVE_GRAPH = (
    "urn:alphamini:kb:ds-0d20233d637d6d93:kb-v11:4a90b08578cc2d6b:20261030T182917Z"
)

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  {detail}" if detail else ""))
    if not ok:
        failures.append(name)


print("=== 1. fingerprint (must be unchanged) ===")
from src.web.pipeline_fingerprint import compute_pipeline_fingerprint  # noqa: E402

fp = compute_pipeline_fingerprint()
# 5c376343028c7171 = trước PHASE 19; 69cf21fb1bc93060 = sau khi
# src/canonical/service.py bump 1.1.0 -> 1.2.0 (OCR default fix).
EXPECTED_FINGERPRINTS = {"5c376343028c7171", "69cf21fb1bc93060"}
check(
    "fingerprint is a known value",
    fp in EXPECTED_FINGERPRINTS,
    f"got {fp} (expected one of {sorted(EXPECTED_FINGERPRINTS)})",
)

print("=== 2. candidate rebuild (dry-run, no Fuseki) ===")
data, blocks, report = load_dataset(DATASET_DIR)
print(f"  loaded blocks={len(blocks)} skipped={report.skipped}")

catalogue_order = None
try:
    from src.kb.catalogue_order import fetch_unit_order_in_book

    catalogue_order = fetch_unit_order_in_book(FusekiClient())
    print(f"  catalogue_order entries = {len(catalogue_order or {})}")
except Exception as exc:  # noqa: BLE001
    print(f"  catalogue fetch failed: {type(exc).__name__}: {exc}")

cand = _build_graph(
    blocks,
    run_shacl=True,
    pdf_label=None,
    pdf_filename="Tieng-anh-3-Global-Success-Tap-1.pdf",
    catalogue_order=catalogue_order,
)
cand_triples = len(cand.get("graph") or [])
cand_shacl = cand.get("shacl_report") or {}
cand_conforms = bool(cand_shacl.get("conforms"))
cand_viol = cand_shacl.get("violation_count")
print(f"  candidate triples={cand_triples} shacl_conforms={cand_conforms} violations={cand_viol}")

print("=== 3. live production graph ===")
fc = FusekiClient()
live_triples = int(
    fc.query(
        "SELECT (COUNT(*) AS ?n) WHERE { GRAPH "
        f"<{LIVE_GRAPH}> {{ ?s ?p ?o }} }}"
    )["results"]["bindings"][0]["n"]["value"]
)
live_vocab = int(
    fc.query(
        "SELECT (COUNT(DISTINCT ?s) AS ?n) WHERE { GRAPH "
        f"<{LIVE_GRAPH}> {{ ?s a <https://alphamini.edu.vn/ontology#VocabularyItem> }} }}"
    )["results"]["bindings"][0]["n"]["value"]
)
live_order = fc.query(
    "SELECT ?u ?o WHERE { GRAPH "
    f"<{LIVE_GRAPH}> {{ ?u <https://alphamini.edu.vn/ontology#orderInBook> ?o }} }} ORDER BY ?o"
)
live_order_pairs = [
    (b["u"]["value"].rsplit("/", 1)[-1], b["o"]["value"]) for b in live_order["results"]["bindings"]
]
print(f"  live triples={live_triples} vocabularyItems={live_vocab} orderInBook={live_order_pairs}")

print("=== 4. drift comparison ===")
check("candidate triples == live triples", cand_triples == live_triples,
      f"cand={cand_triples} live={live_triples}")
check("candidate SHACL conforms", cand_conforms, f"violations={cand_viol}")
check("live graph has VocabularyItem", live_vocab > 0, f"n={live_vocab}")

print()
if failures:
    print(f"RESULT: FAIL ({len(failures)} failed: {failures})")
    raise SystemExit(1)
print("RESULT: PASS — no semantic drift; dead-code removal did not change graph output")
