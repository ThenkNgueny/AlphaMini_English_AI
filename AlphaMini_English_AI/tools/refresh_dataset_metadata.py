#!/usr/bin/env python3
"""Refresh ``metadata.json`` of every Dataset from its on-disk truth.

Why
---
``metadata.json`` is the *reporting* artefact: the UI, the CLI and the
operator read it.  Before the fix its ``status`` was hard-coded to
``"SUCCESS"``, so a Dataset that holds 2 of 76 pages announced itself
as a completed ingestion, and the page accounting lived only in the
hidden ``.dataset_state.json``.

The writer now computes the status and the page accounting, but the
Datasets that were written *before* the fix still carry the old
metadata.  This tool recomputes it from the data that is already on
disk — it does **not** re-ingest anything, does **not** touch
``dataset.json`` and does **not** publish anything.

Safety
------
* ``--apply`` is required to write.  Without it the tool only reports
  what it *would* change.
* The tool never writes ``dataset.json`` and never touches Fuseki.
* It is idempotent: running it twice changes nothing the second time.
* It refuses to run when the state file is missing (it cannot tell a
  partial Dataset from a complete one without it).

Usage::

    env -u PYTHONPATH .venv/Scripts/python.exe tools/refresh_dataset_metadata.py
    env -u PYTHONPATH .venv/Scripts/python.exe tools/refresh_dataset_metadata.py --apply
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.dataset_identity import is_artifact_dir_name  # noqa: E402
from src.ingestion.dataset_writer import _page_accounting, _dataset_status_value  # noqa: E402

DATASETS_ROOT = ROOT / "data" / "datasets"


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _dataset_dirs(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    out = []
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        if is_artifact_dir_name(d.name):
            continue
        if (d / "dataset.json").is_file():
            out.append(d)
    return out


def _plan(ds_dir: Path) -> dict | None:
    """Compute the metadata a Dataset *should* carry.  Read-only."""
    dataset_json = _read_json(ds_dir / "dataset.json")
    meta_path = ds_dir / "metadata.json"
    meta = _read_json(meta_path)
    state_path = ds_dir / ".dataset_state.json"
    if not state_path.is_file():
        return {
            "dataset": ds_dir.name,
            "skipped": "no .dataset_state.json — cannot tell partial from complete",
        }

    pages = dataset_json.get("pages") or []
    processed = set()
    for page in pages:
        try:
            processed.add(int(page.get("page_number")))
        except (TypeError, ValueError):
            continue

    total = dataset_json.get("total_pages") or meta.get("total_pages") or 0
    try:
        total = int(total)
    except (TypeError, ValueError):
        total = 0

    failed = set()
    state = _read_json(state_path)
    for p in state.get("failed_pages") or []:
        try:
            failed.add(int(p))
        except (TypeError, ValueError):
            continue

    proc, fail, missing = _page_accounting(ds_dir, processed, failed, total)
    status = _dataset_status_value(ds_dir, proc, fail, total)

    new_meta = dict(meta)
    new_meta["status"] = status
    new_meta["failed_pages"] = sorted(fail)
    new_meta["missing_pages"] = missing
    new_meta.setdefault("total_pages", total)
    new_meta["processed_pages"] = sorted(proc)

    changed = {
        k: (meta.get(k), new_meta[k])
        for k in ("status", "failed_pages", "missing_pages")
        if meta.get(k) != new_meta[k]
    }
    return {
        "dataset": ds_dir.name,
        "status": status,
        "processed": len(proc),
        "total": total,
        "failed": sorted(fail),
        "missing": missing,
        "changed": changed,
        "meta_path": meta_path,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="write the refreshed metadata")
    ap.add_argument("--root", type=Path, default=DATASETS_ROOT)
    args = ap.parse_args()

    dirs = _dataset_dirs(Path(args.root))
    if not dirs:
        print(f"no Datasets under {args.root}")
        return 1

    changed_count = 0
    for ds_dir in dirs:
        plan = _plan(ds_dir)
        if plan is None:
            continue
        if "skipped" in plan:
            print(f"{plan['dataset']:<32} SKIPPED — {plan['skipped']}")
            continue
        if not plan["changed"]:
            print(
                f"{plan['dataset']:<32} OK    status={plan['status']} "
                f"pages={plan['processed']}/{plan['total']}"
            )
            continue
        changed_count += 1
        print(
            f"{plan['dataset']:<32} CHANGE status={plan['status']} "
            f"pages={plan['processed']}/{plan['total']} missing={len(plan['missing'])}"
        )
        for key, (old, new) in plan["changed"].items():
            print(f"    {key}: {old!r} -> {new!r}")
        if args.apply:
            meta = _read_json(plan["meta_path"])
            meta["status"] = plan["status"]
            meta["failed_pages"] = plan["failed"]
            meta["missing_pages"] = plan["missing"]
            meta["processed_pages"] = sorted(set(meta.get("processed_pages") or []))
            plan["meta_path"].write_text(
                json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(f"    -> written {plan['meta_path']}")

    print(
        f"\ndatasets={len(dirs)} changed={changed_count} "
        f"mode={'APPLY' if args.apply else 'DRY-RUN'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
