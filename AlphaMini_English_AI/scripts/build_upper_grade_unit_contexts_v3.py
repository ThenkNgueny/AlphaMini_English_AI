"""Build source-verified teaching-context profiles for EVERY real Grade 6-12 Unit.

Read-only on PDF, canonical Dataset, RDF, and Fuseki. The derived JSON
contains headings printed after 'THIS UNIT INCLUDES', quoted activities and
sentences with SHA SourceBlock/page references. No LLM hallucinations.
"""
from __future__ import annotations
import json
from pathlib import Path
from collections import defaultdict
from src.ingestion.grade_collections import build_collections
from src.kb.identity_keys_v3 import validate_disk_dataset
from src.question_answering.service import QAService
from src.question_answering.source_typed_listing_v3 import _source_ranges
from src.question_answering.source_unit_keyword_v3 import _unit_sections
from src.question_answering.unit_understanding_v1 import build_unit_profile, persist_unit_profile
from src.question_answering.unit_semantic_context_v2 import enrich_main_context

BASE=Path.cwd()
OUT=Path("data/reports/upper_grade_unit_context_20261118.json")


def run():
    catalogue=build_collections()
    service=QAService()
    result=[]
    for collection in catalogue["collections"]:
        grade=int(collection["grade"])
        if grade<6:continue
        for source in collection["children"]:
            vol=int(source["volume"])
            sha=source["source_sha256"]
            graph="urn:alphamini:kb-v3:source:"+sha
            folder=Path("data/datasets")/source["dataset_id"]
            key=validate_disk_dataset(folder)
            if not key.complete or key.sha256!=sha:
                raise ValueError(f"Source keys not validated: G{grade} V{vol}")
            data=json.loads((folder/"dataset.json").read_text("utf8"))
            indexed=_unit_sections(service,[graph],_source_ranges(service,[graph]))[graph]
            sections=sorted(indexed["sections"],key=lambda x:(int(x[0]),x[1]!="break"))
            verified=[(i,row) for i,row in enumerate(sections) if row[1]=="unit"]
            if not verified:
                raise ValueError(f"Zero source-verified Units: G{grade} V{vol}")
            for i,(start,kind,number,title) in verified:
                if not title or number is None:
                    raise ValueError(f"Missing printed Unit title: G{grade} V{vol} U{number}")
                stop=int(sections[i+1][0]) if i+1<len(sections) else key.total_pages+1
                stop=min(stop,int(start)+15)
                if stop<=start:
                    raise ValueError(f"Non-positive Unit span: G{grade} V{vol} U{number}")
                rows=[]
                for page in data["pages"]:
                    pn=int(page["page_number"])
                    if not start<=pn<stop:continue
                    for block in page["blocks"]:
                        if block["block_id"] not in key.seen_blocks:
                            raise ValueError("Unverified block identity")
                        rows.append({
                            "graph":graph,"block":block["block_id"],
                            "page":str(pn),"label":block.get("normalized_text",""),
                            "kind":block.get("content_type",""),
                        })
                chosen={"graph":graph,"grade":grade,"volume":vol,
                        "number":number,"title":title,"first":start,"stop":stop,
                        "header_block":indexed.get("heading_blocks",{}).get(number,"")}
                profile=enrich_main_context(
                    build_unit_profile(chosen,rows),use_model=False,
                )
                source_ref={b["block_id"] for page in data["pages"] for b in page["blocks"]
                            if start<=int(page["page_number"])<stop}
                outline=profile.get("printed_learning_outline") or {}
                fields=outline.get("fields",[])
                for field in fields:
                    for ev in field["evidence"]:
                        if ev["block"] not in source_ref or ev["graph"]!=graph:
                            raise ValueError("Unit printed syllabus cites another source")
                path,changed=persist_unit_profile(profile)
                result.append({
                    "grade":grade,"volume":vol,"unit":int(number),"title":title,
                    "start_page":int(start),"end_page_exclusive":int(stop),
                    "source_graph":graph,"source_block_count":profile["source_block_count"],
                    "profile_path":str(path),"profile_changed":changed,
                    "printed_syllabus_fields":len(fields),
                    "printed_syllabus_categories":[f.get("label_vi","") for f in fields],
                    "context_status":(profile.get("main_context") or {}).get("status"),
                    "context_evidence_count":len((profile.get("main_context") or {}).get("evidence") or []),
                    "manual_teacher_review_required":True,
                })
                print("PROFILE",grade,vol,number,title,"SYLLABUS",len(fields),
                      "BLOCKS",len(rows),flush=True)
    expected=78 # true chapter headings in eight official Grade 6-12 PDFs
    if len(result)!=expected:
        raise ValueError(f"Expected {expected} real Units, built {len(result)}")
    summaries={}
    for item in result:
        k=str(item["grade"])
        summaries[k]=summaries.get(k,0)+1
    output={
        "status":"ALL_SOURCE_GROUNDED_DRAFT_PROFILES_BUILT",
        "unit_count":len(result),
        "by_grade":summaries,
        "with_printed_syllabus":sum(i["printed_syllabus_fields"]>0 for i in result),
        "with_main_context_evidence":sum(i["context_evidence_count"]>0 for i in result),
        "teacher_review_completed":False,
        "warning":"Source-backed derived summaries, not teacher-approved official outcomes.",
        "units":result,
    }
    OUT.parent.mkdir(parents=True,exist_ok=True)
    tmp=OUT.with_suffix(".pending")
    tmp.write_text(json.dumps(output,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    tmp.replace(OUT)
    print("PROFILE_SUMMARY",json.dumps({k:v for k,v in output.items() if k!="units"},ensure_ascii=False),flush=True)


if __name__=="__main__":
    run()
