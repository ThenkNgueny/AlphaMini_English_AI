"""Wait for verified completion of all 630 PDF pages, then build v3 offline.

This is a local process supervisor, NOT a ChatGPT background promise.
No production Fuseki/DB/Git operations. The default command is read-only.
Run --execute only as a managed long-running NEXORA process.

Once the existing OCR supervisor status is SUCCESS AND all eight SHA-based
Dataset JSONs have been validated as COMPLETE, launch the strict offline
v3 release-candidate builder exactly once. Capture exit status and output
in data/reports/v3_auto_finalization.json. No fake semantic/QA approval.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from scripts.finalize_v3_staging import source_plan
from src.kb.identity_keys_v3 import validate_disk_dataset

OCR_REPORT=Path("data/reports/v3_ocr_supervisor_progress.json")
FINALIZATION_REPORT=Path("data/reports/v3_auto_finalization.json")


def status_snapshot()->dict:
    children,_=source_plan()
    processed=0
    missing=[]
    for child in children:
        folder=Path("data/datasets")/child["dataset_id"]
        try:
            keys=validate_disk_dataset(folder)
            if keys.sha256!=child["source_sha256"]:
                raise ValueError("SHA does not match PDF")
            processed+=len(keys.seen_pages)
            if not keys.complete:
                missing.append(child["dataset_id"])
        except Exception as exc:
            missing.append(child["dataset_id"]+" ("+str(exc)[:100]+")")
    report={}
    if OCR_REPORT.exists():
        report=json.loads(OCR_REPORT.read_text(encoding="utf-8"))
    return {
        "processed_pages":processed,
        "expected_pages":630,
        "missing_sources":missing,
        "ocr_status":report.get("status","UNKNOWN"),
        "ocr_failed_windows":len(report.get("failed_windows") or []),
        "ready":(
            processed==630 and not missing
            and report.get("status")=="SUCCESS"
            and not report.get("failed_windows")
        ),
    }


def _write_report(payload:dict,location:Path)->None:
    location.parent.mkdir(parents=True,exist_ok=True)
    pending=location.with_suffix(".json.pending")
    pending.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    os.replace(pending,location)


def run(*,execute=False,poll_seconds=120,limit_hours=22)->dict:
    if poll_seconds<15 or limit_hours<=0:
        raise ValueError("Invalid polling interval / max duration")
    snapshot=status_snapshot()
    if not execute:
        return {"status":"READ_ONLY_PLAN",**snapshot,
                "production_written":False}
    deadline=time.monotonic()+limit_hours*3600
    while time.monotonic()<deadline:
        snapshot=status_snapshot()
        if snapshot["ocr_status"] in ("PARTIAL_FAILURE","FAILED"):
            report={"status":"OCR_FAILED","production_written":False,**snapshot}
            _write_report(report,FINALIZATION_REPORT)
            return report
        if snapshot["ready"]:
            # No OCR worker can still be writing if the sole supervisor has
            # marked SUCCESS; validate again in the finalizer anyway.
            command=[sys.executable,"-m","scripts.finalize_v3_staging","--execute"]
            result=subprocess.run(
                command,cwd=Path.cwd(),text=True,encoding="utf-8",
                errors="replace",stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,check=False,
            )
            final=Path("data/reports/v3_finalization_checkpoint.json")
            final_status=None
            if final.is_file():
                final_status=json.loads(final.read_text(encoding="utf-8")).get("status")
            build_success=final_status in ("ACCEPTED","TECHNICAL_BUILD_DONE_REVIEW_REQUIRED")
            report={
                "status":"OFFLINE_BUILD_DONE_PENDING_REVIEW" if build_success
                          else "OFFLINE_BUILD_FAILED",
                "finalizer_exit_code":result.returncode,
                "finalizer_excerpt":result.stdout[-6000:],
                "timestamp_utc":datetime.now(timezone.utc).isoformat(),
                **snapshot,
                "production_written":False,
            }
            report["finalizer_checkpoint"]=final_status
            _write_report(report,FINALIZATION_REPORT)
            return report
        time.sleep(poll_seconds)
    report={"status":"TIMEOUT_WAITING_FOR_VERIFIED_OCR",
            "production_written":False,**snapshot}
    _write_report(report,FINALIZATION_REPORT)
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute",action="store_true")
    parser.add_argument("--poll-seconds",type=int,default=120)
    parser.add_argument("--limit-hours",type=float,default=22)
    args=parser.parse_args()
    outcome=run(execute=args.execute,poll_seconds=args.poll_seconds,
                limit_hours=args.limit_hours)
    print(json.dumps({k:v for k,v in outcome.items() if k!="finalizer_excerpt"},
                     ensure_ascii=False),flush=True)
    return 0 if outcome["status"] in ("READ_ONLY_PLAN","OFFLINE_BUILD_DONE_PENDING_REVIEW") else 2


if __name__=="__main__":
    raise SystemExit(main())
