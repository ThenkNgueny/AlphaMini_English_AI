"""Run eight official Global Success scanned-book ingests with bounded concurrency.

Progress is durable in per-book data/reports/global_success_6_12_ingestion.
Finalization happens ONLY if every canonical+Dataset+RDF SHACL stage succeeds.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import subprocess
import sys
import time

BOOKS = [(6,1),(6,2),*((grade,1) for grade in range(7,13))]


def worker(grade:int,volume:int)->dict:
    env=dict(os.environ)
    env["PYTHONIOENCODING"]="utf-8"
    cmd=[sys.executable,"-u","-m","scripts.ingest_global_success_extension_v3",
         "--grade",str(grade),"--volume",str(volume)]
    p=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
        text=True,encoding="utf-8",errors="replace",bufsize=1,env=env)
    lines=[]
    for line in p.stdout:
        line=line.rstrip()
        lines.append(line)
        print(f"[G{grade}-V{volume}] {line}",flush=True)
    code=p.wait()
    return {"grade":grade,"volume":volume,"exit_code":code,
            "last_output":lines[-8:]}


def run(concurrency:int, publish:bool):
    began=time.monotonic()
    print("NEW_SOURCES",BOOKS,"CONCURRENCY",concurrency,flush=True)
    results=[]
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures={pool.submit(worker,g,v):(g,v) for g,v in BOOKS}
        for task in as_completed(futures):
            r=task.result()
            results.append(r)
            print("STAGE_RESULT",r["grade"],r["volume"],
                  r["exit_code"],"elapsed",round(time.monotonic()-began,1),flush=True)
    bad=[(r["grade"],r["volume"]) for r in results if r["exit_code"]!=0]
    if bad:
        print("OCR_SHACL_INCOMPLETE",bad,"refusing publication",flush=True)
        return 2
    print("ALL_EIGHT_SOURCES_OCR_SHACL_VERIFIED",
          round(time.monotonic()-began,1),flush=True)
    cmd=[sys.executable,"-u","-m","scripts.finalize_global_success_extension_v3"]
    if publish:
        cmd.append("--publish-approved")
    status=subprocess.run(cmd,env={**os.environ,"PYTHONIOENCODING":"utf-8"})
    print("FINALIZE_EXIT",status.returncode,flush=True)
    return status.returncode


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--workers",type=int,default=3,choices=range(1,6))
    parser.add_argument("--publish-approved",action="store_true")
    args=parser.parse_args()
    sys.exit(run(args.workers,args.publish_approved))
