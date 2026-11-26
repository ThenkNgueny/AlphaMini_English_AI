"""Crash-resilient, resumable Global Success OCR supervisor.

A PaddleOCR helper process can crash after a long OCR session on Windows.
Run each small page window in a FRESH Python process, with retries and a
single-page diagnostic fallback. Never marks failed pages as complete;
existing SHA-256 Dataset JSON is merged, never renamed/recreated.

Read-only plan:
    python -m scripts.resume_corpus_supervised
Real execution:
    python -m scripts.resume_corpus_supervised --execute --window-pages 12
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from src.ingestion.grade_collections import build_collections


def page_windows(catalogue:dict, *, window_pages:int=12,
                 only_grade:int|None=None,max_pages_per_source:int|None=None)->list[dict]:
    if window_pages<1 or (max_pages_per_source is not None and max_pages_per_source<1):
        raise ValueError("window_pages and max_pages_per_source must be positive")
    jobs=[]
    for collection in catalogue["collections"]:
        grade=collection["grade"]
        if only_grade is not None and grade!=only_grade:
            continue
        for child in collection["children"]:
            missing=list(child["missing_pages"])
            if max_pages_per_source is not None:
                missing=missing[:max_pages_per_source]
            for offset in range(0,len(missing),window_pages):
                jobs.append({
                    "grade":grade, "volume":child["volume"],
                    "dataset_id":child["dataset_id"],
                    "source_sha256":child["source_sha256"],
                    "page_numbers":missing[offset:offset+window_pages],
                })
    return jobs


def _remaining_for_window(window:dict, *, source_root:Path,datasets_root:Path)->list[int]:
    fresh=build_collections(source_root,datasets_root)
    match=next(
        b for g in fresh["collections"] if g["grade"]==window["grade"]
        for b in g["children"] if b["volume"]==window["volume"]
    )
    if match["source_sha256"]!=window["source_sha256"] or match["dataset_id"]!=window["dataset_id"]:
        raise RuntimeError("Physical Dataset SHA changed during supervised OCR")
    return sorted(set(window["page_numbers"]).intersection(match["missing_pages"]))


def _invoke_window(window:dict,pages:list[int],*,batch_size:int)->tuple[int,str]:
    args=[
        sys.executable,"-m","scripts.resume_full_corpus","--execute",
        "--grade",str(window["grade"]),"--volume",str(window["volume"]),
        "--only-pages",",".join(map(str,pages)),
        "--batch-size",str(min(batch_size,len(pages))),
    ]
    result=subprocess.run(
        args,
        cwd=Path.cwd(),
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    return result.returncode,result.stdout[-5000:]


def _one_window(window:dict,*,source_root:Path,datasets_root:Path,
                batch_size:int,max_attempts:int)->dict:
    requested=window["page_numbers"]
    remaining=_remaining_for_window(window,source_root=source_root,datasets_root=datasets_root)
    if not remaining:
        return {**window,"status":"ALREADY_PROCESSED","remaining":[]}
    notes=[]
    for attempt in range(max_attempts):
        code,output=_invoke_window(window,remaining,batch_size=batch_size)
        remaining=_remaining_for_window(window,source_root=source_root,datasets_root=datasets_root)
        notes.append({"attempt":attempt+1,"exit_code":code,
                      "pages_remaining":remaining,"log_excerpt":output[-800:]})
        if not remaining:
            return {**window,"status":"COMPLETE","remaining":[],"attempts":notes}

    # Fail closed per page: isolate a poison page without losing successful
    # neighbors; each still needs its original evidence and JSON ID.
    for page in list(remaining):
        for attempt in range(max_attempts):
            code,output=_invoke_window(window,[page],batch_size=1)
            still=_remaining_for_window(window,source_root=source_root,datasets_root=datasets_root)
            notes.append({"page":page,"single_page_attempt":attempt+1,
                          "exit_code":code,"page_still_missing":page in still,
                          "log_excerpt":output[-600:]})
            if page not in still:
                break
    remaining=_remaining_for_window(window,source_root=source_root,datasets_root=datasets_root)
    return {**window,
            "status":"COMPLETE" if not remaining else "FAILED_PAGES_REMAIN",
            "remaining":remaining,
            "attempts":notes}


def _write_checkpoint(target:Path,payload:dict)->None:
    target.parent.mkdir(parents=True,exist_ok=True)
    temp=target.with_suffix(".json.pending")
    temp.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    os.replace(temp,target)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute",action="store_true")
    parser.add_argument("--window-pages",type=int,default=12)
    parser.add_argument("--batch-size",type=int,default=4)
    parser.add_argument("--max-attempts",type=int,default=2)
    parser.add_argument("--only-grade",type=int,choices=(1,2,3,4,5))
    parser.add_argument("--max-pages-per-source",type=int,default=None)
    parser.add_argument("--source-root",type=Path,default=Path("TaiLieu"))
    parser.add_argument("--datasets-root",type=Path,default=Path("data/datasets"))
    parser.add_argument("--checkpoint",type=Path,default=Path("data/reports/v3_ocr_supervisor_progress.json"))
    args=parser.parse_args()
    if any(x<1 for x in (args.window_pages,args.batch_size,args.max_attempts)):
        parser.error("window-pages, batch-size and max-attempts must be >= 1")
    catalogue=build_collections(args.source_root,args.datasets_root)
    jobs=page_windows(catalogue,window_pages=args.window_pages,only_grade=args.only_grade,
                      max_pages_per_source=args.max_pages_per_source)
    planned=sum(len(j["page_numbers"]) for j in jobs)
    print(json.dumps({"mode":"EXECUTE" if args.execute else "PLAN",
                      "windows":len(jobs),"missing_pages_planned":planned,
                      "preview":jobs[:5]},ensure_ascii=False),flush=True)
    if not args.execute:
        return 0
    report={"status":"RUNNING","windows_planned":len(jobs),
            "pages_planned":planned,"completed_windows":0,
            "failed_windows":[],"results":[]}
    _write_checkpoint(args.checkpoint,report)
    for i,window in enumerate(jobs,1):
        print(json.dumps({"event":"worker_start","window":i,"total":len(jobs),
                          "dataset":window["dataset_id"],"pages":window["page_numbers"]}),flush=True)
        try:
            outcome=_one_window(window,source_root=args.source_root,
                                datasets_root=args.datasets_root,
                                batch_size=args.batch_size,max_attempts=args.max_attempts)
        except Exception as exc:
            outcome={**window,"status":"EXCEPTION","remaining":window["page_numbers"],
                     "error":str(exc)}
        report["results"].append(outcome)
        if outcome["status"] not in ("COMPLETE","ALREADY_PROCESSED"):
            report["failed_windows"].append({
                "grade":window["grade"],"volume":window["volume"],
                "pages":outcome["remaining"],"status":outcome["status"],
            })
        else:
            report["completed_windows"]+=1
        fresh=build_collections(args.source_root,args.datasets_root)
        report["processed_pages_total"]=sum(
            len(b["processed_pages"]) for g in fresh["collections"] for b in g["children"]
        )
        report["finished_at_utc"]=datetime.now(timezone.utc).isoformat()
        _write_checkpoint(args.checkpoint,report)
        print(json.dumps({"event":"worker_finish","window":i,
                          "dataset":window["dataset_id"],
                          "status":outcome["status"],
                          "missing":outcome["remaining"],
                          "processed_pages_total":report["processed_pages_total"]},
                         ensure_ascii=False),flush=True)
    report["status"]="SUCCESS" if not report["failed_windows"] else "PARTIAL_FAILURE"
    _write_checkpoint(args.checkpoint,report)
    return 0 if report["status"]=="SUCCESS" else 2


if __name__=="__main__":
    raise SystemExit(main())
