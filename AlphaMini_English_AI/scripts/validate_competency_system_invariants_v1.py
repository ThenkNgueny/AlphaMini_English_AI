"""Execute CQ14/CQ15 system contracts exclusively through isolated pytest fixtures.

CQ14: repeated PDF/page ingests do not create duplicate pages or annotations.
CQ15: stale/falsified source pages, blocks and semantic identity ledgers fail closed.
Never touches a live Fuseki graph, original PDF or production Dataset JSON.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/reports/qa/competency_system_invariants_v1.json"
SUITES = {
    "CQ14": [
        "tests/test_bug5_dataset_writes.py",
        "tests/test_incremental_annotation_conflicts.py",
    ],
    "CQ15": [
        "tests/test_identity_collision_gate_v3.py",
        "tests/test_reviewed_identity_staging_v3.py",
    ],
}


def execute(*, python: str = sys.executable, timeout: int = 180) -> dict:
    results = {}
    for cq, cases in SUITES.items():
        for path in cases:
            if not (ROOT / path).is_file():
                raise ValueError("Missing local synthetic regression fixture: " + path)
        with tempfile.TemporaryDirectory(prefix="alphamini-cq-check-") as tmp:
            xml = Path(tmp) / "junit.xml"
            proc = subprocess.run([
                python, "-m", "pytest", "-q", "--disable-warnings",
                "--junitxml=" + str(xml), *cases,
            ], cwd=ROOT, capture_output=True, text=True, timeout=timeout)
            tests, failures, errors, skipped = 0, 0, 0, 0
            if xml.is_file():
                tree = ET.parse(xml).getroot()
                for suite in tree.iter("testsuite"):
                    tests += int(suite.get("tests", "0"))
                    failures += int(suite.get("failures", "0"))
                    errors += int(suite.get("errors", "0"))
                    skipped += int(suite.get("skipped", "0"))
            results[cq] = {
                "test_targets": cases, "executed": tests,
                "passed": tests - failures - errors - skipped,
                "failed": failures, "errors": errors, "skipped": skipped,
                "exit_code": proc.returncode,
                "status": ("ISOLATED_SYSTEM_CONTRACT_PASS"
                           if proc.returncode == 0 and tests > 0 and
                           not (failures or errors or skipped)
                           else "SYSTEM_CONTRACT_UNVERIFIED"),
                "pytest_summary_tail": (proc.stdout + "\n" + proc.stderr)[-2500:],
            }
    return {
        "schema_version": 1,
        "status": ("ISOLATED_CQ14_CQ15_PASS"
                   if all(r["status"] == "ISOLATED_SYSTEM_CONTRACT_PASS" for r in results.values())
                   else "ISOLATED_CQ14_CQ15_FAIL"),
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "environment": "ISOLATED_PYTEST_FIXTURES_NO_PRODUCTION_WRITES",
        "fixture_sha256": {
            path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest()
            for paths in SUITES.values() for path in paths
        },
        "note": ("These are synthetic system invariant tests and are NOT human "
                 "Gold QA, actual live-ingestion acceptance or lexical OCR validation."),
        "invariants": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--timeout-per-suite", type=int, default=180)
    args = parser.parse_args()
    report = execute(timeout=max(20, args.timeout_per_suite))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    pending = args.out.with_suffix(args.out.suffix + ".pending")
    pending.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", "utf8")
    os.replace(pending, args.out)
    print(json.dumps({
        "status": report["status"],
        "invariants": {k: {x: v[x] for x in ("executed", "passed", "failed", "status")}
                       for k, v in report["invariants"].items()},
        "report": str(args.out),
    }, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "ISOLATED_CQ14_CQ15_PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
