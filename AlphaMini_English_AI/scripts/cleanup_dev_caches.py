"""Remove only Python-generated caches from src/tests/tools/scripts, never test evidence.

Dry-run by default. --execute deletes __pycache__ and .pytest_cache
directories *only*, with a JSON manifest. It explicitly never scans
data/datasets, TaiLieu, ontology, docs, reports, or the historical Test/ area.

Usage:
  python -m scripts.cleanup_dev_caches
  python -m scripts.cleanup_dev_caches --execute
"""
from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

ALLOWED = ("src", "tests", "tools", "scripts")
CACHE_NAMES = frozenset(("__pycache__", ".pytest_cache"))


def candidates(root: Path) -> list[Path]:
    targets: list[Path] = []
    for dirname in ALLOWED:
        directory = root / dirname
        if not directory.is_dir() or directory.is_symlink():
            continue
        for item in directory.rglob("*"):
            if item.is_symlink() or not item.is_dir() or item.name not in CACHE_NAMES:
                continue
            if any(parent.name in CACHE_NAMES for parent in item.parents):
                continue
            try:
                relative = item.resolve().relative_to(root.resolve())
            except ValueError:
                continue
            if relative.parts[0] != dirname:
                continue
            targets.append(item)
    return sorted(set(targets))


def byte_size(path: Path) -> tuple[int, int]:
    bytes_total, count = 0, 0
    for item in path.rglob("*"):
        if item.is_file() and not item.is_symlink():
            bytes_total += item.stat().st_size
            count += 1
    return bytes_total, count


def main() -> int:
    parser = argparse.ArgumentParser(description="Safe cache-only cleanup")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--report", type=Path,
                        default=Path("data/reports/source_cache_cleanup_latest.json"))
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    rows = []
    for path in candidates(root):
        size, count = byte_size(path)
        relative = str(path.relative_to(root)).replace("\\", "/")
        if args.execute:
            # Ignore caches still open in Windows: report the failure;
            # never try an elevated deletion or force-kill application.
            try:
                shutil.rmtree(path)
                status = "DELETED"
            except OSError as exc:
                status = "ERROR: " + str(exc)
        else:
            status = "DRY_RUN"
        rows.append({"path": relative, "bytes": size,
                     "file_count": count, "status": status})
    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "mode": "EXECUTE" if args.execute else "DRY_RUN",
        "allowed_roots": ALLOWED, "cache_names": sorted(CACHE_NAMES),
        "tested_python_source_files_deleted": 0,
        "dataset_files_deleted": 0,
        "evidence_files_deleted": 0,
        "directories": rows,
        "reclaimed_bytes": sum(item["bytes"] for item in rows
                               if item["status"] == "DELETED"),
        "errors": [item for item in rows if item["status"].startswith("ERROR:")],
    }
    target = args.report if args.report.is_absolute() else root / args.report
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                      encoding="utf-8")
    print(json.dumps({"mode": report["mode"], "cache_dirs": len(rows),
                      "reclaimed_bytes": report["reclaimed_bytes"],
                      "errors": len(report["errors"]), "report": str(target)}))
    return 0 if not report["errors"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
