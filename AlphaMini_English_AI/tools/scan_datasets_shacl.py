#!/usr/bin/env python3
"""Read-only SHACL scan of every Dataset directory.

Builds the KB graph in memory for each Dataset and reports the SHACL
outcome.  Nothing is written, nothing is published.

Usage:
    env -u PYTHONPATH .venv/Scripts/python.exe tools/scan_datasets_shacl.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.dataset_identity import is_artifact_dir_name
from src.kb.dataset_loader import load_dataset
from src.kb.pipeline import run_pipeline  # noqa: E402


def scan(dataset_dir: Path) -> dict:
    """Build the KB graph of one Dataset in memory and validate it.

    The blocks are read through the *real* loader, so the scan sees
    exactly what the publication path sees (including the ``document_id``
    fallback that gives the provenance URIs their SHA stub instead of the
    literal ``unknown``).
    """
    dataset_json, blocks, report = load_dataset(dataset_dir)
    total_pages = dataset_json.get("total_pages")
    result = run_pipeline(
        blocks,
        pdf_filename=dataset_json.get("source_filename"),
        total_pages=int(total_pages) if total_pages else None,
    )
    shacl_report = result.get("shacl_report") or {}
    return {
        "dataset": dataset_dir.name,
        "blocks": len(blocks),
        "skipped": report.skipped,
        "triples": len(result.get("graph") or []),
        "conforms": shacl_report.get("conforms"),
        "violations": shacl_report.get("violations") or [],
        "route_stats": result.get("route_stats"),
    }


def main() -> int:
    datasets_root = ROOT / "data" / "datasets"
    args = sys.argv[1:]
    if args and Path(args[0]).is_absolute():
        targets = [Path(args[0])]
    else:
        targets = [p for p in sorted(datasets_root.iterdir()) if (p / "dataset.json").is_file()]
        if args:
            targets = [p for p in targets if p.name in args]
    total_bad = 0
    for d in targets:
        # An artifact (manual backup / verification copy) is not a
        # Dataset: its ``dataset.json`` declares the *canonical* id, so
        # the loader refuses it on purpose.  It is reported, but it is
        # not a failing Dataset.
        if is_artifact_dir_name(d.name):
            print(f"{d.name:<48} ARTIFACT (not a Dataset) — skipped")
            continue
        try:
            r = scan(d)
        except Exception as exc:  # noqa: BLE001
            print(f"{d.name}: ERROR {type(exc).__name__}: {exc}")
            total_bad += 1
            continue
        stats = r["route_stats"] or {}
        parent = stats.get("parent_status") or {}
        counts = parent.get("counts") or {}
        gaps = ", ".join(f"{name}={count}" for name, count in counts.items())
        print(
            f"{r['dataset']:<48} blocks={r['blocks']:<5} triples={r['triples']:<6} "
            f"conforms={r['conforms']} violations={len(r['violations'])} "
            f"dropped_orphans={stats.get('dropped_orphans', 0)}"
        )
        if gaps:
            print(f"    hierarchy gaps: {gaps}")
            for gap in parent.get("gaps") or []:
                print(
                    f"      -> {gap.get('instance_uri')} | {gap.get('verdict')} "
                    f"| missing={','.join(gap.get('missing_links') or [])}"
                )
        for v in r["violations"]:
            print(
                f"    -> {v.get('focusNode')} | {v.get('resultPath')} | {v.get('sourceConstraintComponent')}"
            )
        if not r["conforms"]:
            total_bad += 1
    print(f"\ndatasets scanned={len(targets)} failing={total_bad}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
