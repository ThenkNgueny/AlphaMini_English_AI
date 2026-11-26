"""Read-only machine provenance audit for pending v3 semantic / gold reviews.

This verifies Dataset page SHA and source-block links, NOT semantic decisions
and NOT the original PDF. Never modifies approvals, ontology or Fuseki.
Usage:
    python -m scripts.audit_review_evidence_v3
    python -m scripts.audit_review_evidence_v3 --out data/reports/v3_review_evidence_audit.json
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path


def digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def index_sources(datasets_root: Path) -> dict:
    """Build source-block index once, keeping OCR data read-only."""
    sources={}
    for path in sorted(datasets_root.glob("ds-*/dataset.json")):
        data=json.loads(path.read_text(encoding="utf-8"))
        sha=data.get("source_sha256")
        dsid=data.get("dataset_id")
        if not isinstance(sha,str) or len(sha)!=64 or dsid!="ds-"+sha[:16] or dsid!=path.parent.name:
            raise ValueError(f"Bad SHA Dataset identity: {path}")
        if sha in sources:
            raise ValueError("Duplicate physical source identity: "+sha)
        pages={}
        blocks={}
        for page in data["pages"]:
            number=page["page_number"]
            if number in pages:
                raise ValueError(f"Duplicate page {number} in {dsid}")
            pages[number]=page
            for block in page["blocks"]:
                bid=block["block_id"]
                if bid in blocks:
                    raise ValueError(f"Duplicate SourceBlock {bid} in {dsid}")
                blocks[bid]=(number,str(block.get("normalized_text") or ""))
        sources[sha]={
            "dataset_id":dsid,
            "filename":data.get("source_filename"),
            "total_pages":data["total_pages"],
            "pages":pages,
            "blocks":blocks,
        }
    return sources


def audit(
    *,
    datasets_root: Path=Path("data/datasets"),
    identity_csv: Path=Path("data/reports/v3_identity_collision_review.csv"),
    sense_csv: Path=Path("data/reports/v3_word_sense_review.csv"),
    qa_draft: Path=Path("data/reports/v3_qa_multi_intent_review_draft.json"),
)->dict:
    sources=index_sources(datasets_root)
    if len(sources)!=8:
        raise ValueError(f"Expected 8 source datasets, got {len(sources)}")
    findings=[]
    counts=Counter()
    def issue(queue:str,key:str,problem:str):
        counts[queue+"_issues"]+=1
        if len(findings)<50:
            findings.append({"queue":queue,"item":key,"problem":problem})

    with identity_csv.open(encoding="utf-8-sig",newline="") as inp:
        identity=list(csv.DictReader(inp))
    for idx,row in enumerate(identity):
        counts["identity_rows"]+=1
        if row.get("original_decision")=="UNKNOWN":
            counts["identity_unknown"]+=1
        if row.get("review_status")=="APPROVED":
            counts["identity_approved"]+=1
        ds=sources.get(row.get("source_sha256"))
        key=row.get("scoped_key") or f"row-{idx}"
        if not ds or ds["dataset_id"]!=row.get("dataset_id"):
            issue("identity",key,"BAD_DATASET_SHA_OR_ID")
            continue
        for bid,text,page in (
            (row["first_block_id"],row["first_source_text"],row["first_page_number"]),
            (row["block_id"],row["second_source_text"],row["page_number"]),
        ):
            entry=ds["blocks"].get(bid)
            if entry is None:
                issue("identity",key,"SOURCE_BLOCK_MISSING")
            elif entry[0]!=int(page) or entry[1]!=text:
                issue("identity",key,"SOURCE_BLOCK_OR_TEXT_CHANGED")

    with sense_csv.open(encoding="utf-8-sig",newline="") as inp:
        sense=list(csv.DictReader(inp))
    seen_ids=set()
    for idx,row in enumerate(sense):
        counts["word_sense_rows"]+=1
        if row.get("review_status")=="APPROVED":
            counts["word_sense_approved"]+=1
        eid=row.get("evidence_id")
        if eid in seen_ids:
            issue("word_sense",eid or str(idx),"DUPLICATE_EVIDENCE_ID")
        seen_ids.add(eid)
        ds=sources.get(row.get("source_sha256"))
        if not ds or ds["dataset_id"]!=row.get("dataset_id"):
            issue("word_sense",eid or str(idx),"BAD_DATASET_SHA_OR_ID")
            continue
        entry=ds["blocks"].get(row["block_id"])
        if entry is None:
            issue("word_sense",eid,"SOURCE_BLOCK_MISSING")
        elif entry[0]!=int(row["page"]):
            issue("word_sense",eid,"SOURCE_PAGE_CHANGED")

    draft=json.loads(qa_draft.read_text(encoding="utf-8"))
    if not isinstance(draft.get("cases"),list):
        raise ValueError("No Gold QA draft cases")
    seen_questions=set()
    seen_case_ids=set()
    grades=set()
    languages=Counter()
    intents=Counter()
    for idx,case in enumerate(draft["cases"]):
        counts["qa_rows"]+=1
        if case.get("review_status")=="APPROVED":
            counts["qa_approved"]+=1
        case_id=case.get("id") or f"row-{idx}"
        if case_id in seen_case_ids:
            issue("gold_qa",case_id,"DUPLICATE_CASE_ID")
        seen_case_ids.add(case_id)
        question=case.get("question")
        if question in seen_questions:
            issue("gold_qa",case_id,"DUPLICATE_QUESTION")
        seen_questions.add(question)
        languages[case.get("language")]+=1
        intents[case.get("intent")]+=1
        ds=sources.get(case.get("source_sha256"))
        if not ds or ds["dataset_id"]!=case.get("dataset_id"):
            issue("gold_qa",case_id,"BAD_DATASET_SHA_OR_ID")
            continue
        grades.add(ds["dataset_id"])
        page=case.get("page")
        if not isinstance(page,int):
            issue("gold_qa",case_id,"INVALID_PAGE")
            continue
        source_page=ds["pages"].get(page)
        negative=case.get("expected_empty") is True
        if negative:
            if source_page is not None or page<=ds["total_pages"] or case.get("source_block_ids"):
                issue("gold_qa",case_id,"INVALID_NEGATIVE_REFERENCE")
            continue
        if source_page is None:
            issue("gold_qa",case_id,"PAGE_NOT_FOUND")
            continue
        if digest(source_page)!=case.get("page_sha256"):
            issue("gold_qa",case_id,"STALE_PAGE_SHA256")
        evidence=case.get("source_block_ids") or []
        block_text=[]
        for bid in evidence:
            found=ds["blocks"].get(bid)
            if found is None or found[0]!=page:
                issue("gold_qa",case_id,"CITATION_BLOCK_NOT_ON_PAGE")
            else:
                block_text.append(found[1])
        if not evidence:
            issue("gold_qa",case_id,"MISSING_BLOCK_CITATIONS")
        expected=case.get("expected_text") or []
        if not expected or not all(
            any(str(t).casefold().strip() in b.casefold() for b in block_text)
            for t in expected
        ):
            issue("gold_qa",case_id,"EXPECTED_FACT_NOT_IN_CITED_OCR_BLOCK")
        if page<=4 and case.get("intent")=="GET_PAGE_CONTENT":
            counts["qa_early_page_content_requires_lesson_relevance_review"]+=1

    return {
        "status":"MACHINE_SOURCE_PRECHECK_ONLY_NOT_HUMAN_REVIEW",
        "source_datasets":len(sources),
        "source_pages":sum(len(s["pages"]) for s in sources.values()),
        "queues":dict(counts),
        "qa_languages":dict(languages),
        "qa_intents":dict(intents),
        "qa_source_books_represented":len(grades),
        "sample_issues":findings,
        "original_pdf_visual_verification":False,
        "review_statuses_modified":False,
        "independent_gold_approval_granted":False,
        "source_input_sha256":{
            "identity_csv":hashlib.sha256(identity_csv.read_bytes()).hexdigest(),
            "sense_csv":hashlib.sha256(sense_csv.read_bytes()).hexdigest(),
            "qa_draft":hashlib.sha256(qa_draft.read_bytes()).hexdigest(),
        },
    }


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,
                   default=Path("data/reports/v3_review_evidence_audit.json"))
    args=p.parse_args()
    result=audit()
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({
        "status":result["status"],
        "source_datasets":result["source_datasets"],
        "source_pages":result["source_pages"],
        "queues":result["queues"],
        "sample_issues":result["sample_issues"][:6],
        "out":str(args.out),
    },ensure_ascii=True))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
