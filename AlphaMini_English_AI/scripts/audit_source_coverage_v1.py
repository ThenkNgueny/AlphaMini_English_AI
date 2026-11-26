"""Audit current textbook source coverage. Read-only by default.

python -m scripts.audit_source_coverage_v1 --write
python -m scripts.audit_source_coverage_v1 --grade 7 --volume 2
python -m scripts.audit_source_coverage_v1 --check
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
from src.kb.source_coverage_v1 import (
    REPORT, build_source_coverage, coverage_scope,
)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--write", action="store_true", help="Write coverage report atomically")
    p.add_argument("--check", action="store_true", help="Compare report with live registered sources")
    p.add_argument("--grade", type=int)
    p.add_argument("--volume", type=int)
    p.add_argument("--page", type=int)
    p.add_argument("--out", type=Path, default=REPORT)
    args = p.parse_args()
    report = build_source_coverage()
    if args.check:
        if not args.out.is_file():
            raise SystemExit("COVERAGE_REPORT_MISSING: regenerate with --write")
        previous = json.loads(args.out.read_text(encoding="utf8"))
        if previous != report:
            raise SystemExit("COVERAGE_REPORT_STALE: regenerate with --write")
    if args.write:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.out.with_suffix(args.out.suffix + ".pending")
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf8")
        os.replace(temporary, args.out)
    scope = coverage_scope(report, grade=args.grade, volume=args.volume, page=args.page)
    print(json.dumps({
        "report": str(args.out), "report_written": args.write,
        "registered_sources": report["total_registered_sources"],
        "complete_source_datasets": report["complete_source_datasets"],
        "configured_slots": report["total_configured_slots"],
        "unregistered_slots": report["unregistered_slots"],
        "ingested_pages": report["total_ingested_pages"],
        "grade_scope": scope,
        "verified_teacher_gold": False,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
