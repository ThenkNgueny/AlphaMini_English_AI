"""Parallel machine-only QA 384 gate with durable isolated evidence.

The frozen source candidate fixture is never edited. Workers receive
disjoint exact copies of its cases and use the existing strict evaluator in
separate processes/temporary chat databases. This is NOT human Gold.
"""
from __future__ import annotations
import argparse,hashlib,json,subprocess,sys,time,uuid
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
FIXTURE=ROOT/"data/qa_eval/competency_gold_candidates_v1.json"
RUNROOT=ROOT/".runtime/qa_machine_parallel_gate"
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def atomic(path,data):
    temp=path.with_suffix(path.suffix+".tmp")
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
    temp.replace(path)
def source_sha():
    h=hashlib.sha256()
    selected=[]
    for folder in ("src/question_answering","src/web","src/rag"):
        selected.extend((ROOT/folder).glob("*.py"))
    selected.append(ROOT/"data/reviewed/ocr_inner_block_checked_v2.json")
    for f in sorted(selected):
        h.update(f.relative_to(ROOT).as_posix().encode()+b"\0"+bytes.fromhex(digest(f)))
    return h.hexdigest()
def worker(fixture,output,source_aware=False):
    from scripts.competency_gold_v1 import evaluate
    from src.kb.fuseki_client import FusekiClient
    with patch.object(FusekiClient,"update",side_effect=AssertionError("No production writes")),patch.object(FusekiClient,"upload_turtle",side_effect=AssertionError("No production writes")):
        report=evaluate(fixture,gold=False,mode="kb",sample_strategy="sequential",source_aware=source_aware,report_out=output)
    atomic(output,report)
    print("Worker",output.name,report.get("executed"),report.get("verdict_counts"),flush=True)
    return 0
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers",type=int,default=2,choices=(1,2,3))
    p.add_argument("--worker",action="store_true")
    p.add_argument("--fixture",type=Path)
    p.add_argument("--output",type=Path)
    p.add_argument("--source-aware",action="store_true")
    args=p.parse_args()
    if args.worker:
        return worker(args.fixture,args.output,args.source_aware)
    original_sha=digest(FIXTURE)
    fixture=json.loads(FIXTURE.read_text("utf8"))
    cases=fixture["cases"]
    if fixture.get("status")!="DRAFT_PENDING_INDEPENDENT_PDF_REVIEW" or len(cases)!=384 or len({x["id"] for x in cases})!=384:
        raise ValueError("Expected exact 384-row draft; never accept a forged Gold fixture.")
    RUNROOT.mkdir(parents=True,exist_ok=True)
    run=RUNROOT/uuid.uuid4().hex[:12];run.mkdir()
    before=source_sha();t=time.perf_counter()
    print("RUN",run,"fixture",original_sha,"source",before,"workers",args.workers,flush=True)
    atomic(run/"manifest.json",{"status":"RUNNING","fixture_sha256":original_sha,"source_sha256":before,"workers":args.workers,"gold":False})
    workers=[]
    try:
        for i in range(args.workers):
            subset=cases[i::args.workers]
            inp=run/f"worker_{i}_fixture.json";out=run/f"worker_{i}_result.json"
            atomic(inp,{**fixture,"cases":subset})
            log=(run/f"worker_{i}.log").open("wb")
            child=subprocess.Popen([sys.executable,"-B","-m","scripts.qa_machine_parallel_gate_20261229","--worker","--fixture",str(inp),"--output",str(out)]+(["--source-aware"] if args.source_aware else []),cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
            workers.append((i,child,log,out))
        while any(child.poll() is None for _,child,_,_ in workers):
            progress=[]
            for i,child,log,out in workers:
                try: count=(run/f"worker_{i}.log").read_bytes().count(b"POST http://testserver/api/chat")
                except OSError: count=0
                progress.append((i,count,child.poll()))
            print("Progress",progress,flush=True)
            time.sleep(15)
        all_rows=[]
        for i,child,log,out in workers:
            log.close()
            if child.returncode!=0 or not out.is_file():
                raise RuntimeError(f"Worker {i} failed; inspect its local runtime log")
            doc=json.loads(out.read_text("utf8"))
            all_rows.extend(doc["cases"])
        expected={c["id"]:c["evidence_signature"] for c in cases}
        actual={c["id"]:c.get("evidence_signature") for c in all_rows}
        if len(all_rows)!=384 or actual!=expected:
            raise ValueError("Merged exact source fixture identity mismatch")
        counts={label:sum(c.get("verdict")==label for c in all_rows) for label in sorted({c.get("verdict") for c in all_rows})}
        after=source_sha()
        summary={"status":"SILVER_MACHINE_ONLY_NOT_GOLD","executed":len(all_rows),"verdict_counts":counts,
                 "fixture_sha256":original_sha,"exact_case_identity_verified":True,
                 "source_signature_valid":sum(c.get("source_ok") is True for c in all_rows),
                 "stable_source_code":before==after,"source_sha256_before":before,"source_sha256_after":after,
                 "duration_s":round(time.perf_counter()-t,2),"gold":False,
                 "failed_cases":[{"id":c["id"],"cq_id":c.get("cq_id"),"error":c.get("error"),"issues":c.get("issues")} for c in all_rows if c.get("verdict")!="PASS"]}
        if args.source_aware:
            from collections import Counter
            contract=Counter(c.get("source_contract",{}).get("status","MISSING") for c in all_rows)
            summary["source_contract_counts"]=dict(contract)
            summary["source_contract_passed"]=sum(c.get("source_contract",{}).get("passed") is True for c in all_rows)
            summary["source_contract_failed"]=[{"id":c["id"],"detail":c.get("source_contract")} for c in all_rows if c.get("source_contract",{}).get("passed") is not True]
        atomic(run/"combined.json",{**summary,"cases":all_rows})
        atomic(run/"manifest.json",summary)
        print("FINAL",json.dumps(summary,ensure_ascii=False),flush=True)
        return 0 if before==after else 2
    except Exception as exc:
        atomic(run/"manifest.json",{"status":"FAILED","error":str(exc),"fixture_sha256":original_sha})
        raise
    finally:
        for _,child,log,_ in workers:
            if child.poll() is None:child.terminate()
            if not log.closed:log.close()

if __name__=="__main__":
    raise SystemExit(main())
