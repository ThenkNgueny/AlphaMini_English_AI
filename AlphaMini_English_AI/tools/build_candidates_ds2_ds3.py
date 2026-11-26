"""Build + validate KB candidates for Dataset 2 and Dataset 3 (dry-run).

Read-only against production: builds the candidate graph in memory, runs the
SHACL gate, and reports what the candidate would contain.  It never uploads
and never mutates a named graph.  The decision to publish is taken from the
report, not from this script.

Usage:
    .venv/Scripts/python.exe tools/build_candidates_ds2_ds3.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.kb.catalogue_order import fetch_unit_order_in_book  # noqa: E402
from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.kb.fuseki_client import FusekiClient  # noqa: E402
from src.kb.sync_service import _build_graph  # noqa: E402
from src.kb.sync_state import compute_dataset_fingerprint, compute_kb_version  # noqa: E402

DATASETS = ["ds-16c56ba97ee9c2a2", "ds-8181c9225c20091d"]

fc = FusekiClient()
catalogue_order = fetch_unit_order_in_book(fc)
print(f"catalogue_order entries = {len(catalogue_order or {})}\n")

live = fc.list_graphs()

for ds in DATASETS:
    d = ROOT / "data" / "datasets" / ds
    print(f"================ {ds} ================")
    data, blocks, rep = load_dataset(d)
    fp = compute_dataset_fingerprint(data)
    kbv = compute_kb_version(fp)
    print(f"  blocks loaded     : {len(blocks)} (skipped {rep.skipped})")
    print(f"  content types     : {rep.content_type_counts}")
    print(f"  dataset fingerprint: {fp}")
    print(f"  candidate kb_ver  : {kbv}")

    state_path = d / ".kb_state.json"
    if state_path.is_file():
        import json

        st = json.loads(state_path.read_text(encoding="utf-8"))
        print(f"  published kb_ver  : {st.get('kb_version')}")
        print(f"  published graph   : {st.get('graph_uri')}")
        print(f"  published triples : {st.get('triple_count')}")
        stale = st.get("kb_version") != kbv
        print(f"  STALE?            : {stale}")
    else:
        print("  published kb_ver  : (no .kb_state.json)")
        stale = True
        print(f"  STALE?            : {stale} (never published)")

    cand = _build_graph(
        blocks,
        run_shacl=True,
        pdf_label=None,
        pdf_filename=str(data.get("source_filename") or ""),
        catalogue_order=catalogue_order,
    )
    g = cand.get("graph") or []
    shacl = cand.get("shacl_report") or {}
    print(f"  candidate triples : {len(g)}")
    print(f"  candidate SHACL   : conforms={shacl.get('conforms')} "
          f"violations={shacl.get('violation_count')}")
    counts = cand.get("stage_counts") or {}
    print(f"  stage counts      : {counts}")

    # Which graph would this replace?
    own = [g for g in live if f":{ds}:" in g]
    print(f"  graphs owned by ds: {own}")
    for og in own:
        n = fc.count_triples(og)
        print(f"    {n:>6} triples  {og}")
    print()

print("=== production unchanged (read-only script) ===")
