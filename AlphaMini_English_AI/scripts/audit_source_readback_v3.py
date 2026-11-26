"""Closed-world RDF readback against independent stored source Dataset JSON.

Valid SHACL says the shapes are consistent, not that every JSON block made
it into RDF. This audit checks exact (SHA, page, block) evidence and labels.
It uses no Fuseki and makes no changes to source data.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from rdflib import Graph, Literal, Namespace, RDF

from src.kb.identity_keys_v3 import validate_disk_dataset
from src.kb.incremental_v3 import file_sha256

EX=Namespace("https://alphamini.edu.vn/ontology#")

def _same_text(a:str,b:str)->bool:
    return re.sub(r"\s+"," ",str(a or "").strip()) == re.sub(r"\s+"," ",str(b or "").strip())


def audit_one_source(folder:Path,*,rdf_root:Path=Path("data/rdf/v3/sources"),
                     limit:int=30)->dict:
    folder=Path(folder)
    keys=validate_disk_dataset(folder)
    data=json.loads((folder/"dataset.json").read_text(encoding="utf-8"))
    graph_path=Path(rdf_root)/keys.sha256/"source.ttl"
    state_path=graph_path.with_name("state.json")
    issues=[]
    if not graph_path.is_file() or not state_path.is_file():
        return {"dataset_id":keys.dataset_id,"status":"MISSING_GRAPH",
                "issues":["missing source.ttl/state.json"]}
    state=json.loads(state_path.read_text(encoding="utf-8"))
    if state.get("dataset_sha256")!=file_sha256(folder/"dataset.json"):
        return {"dataset_id":keys.dataset_id,"status":"STALE_GRAPH",
                "issues":["dataset content hash changed"]}
    if state.get("rdf_sha256")!=file_sha256(graph_path) or not state.get("shacl_conforms"):
        return {"dataset_id":keys.dataset_id,"status":"UNVALIDATED_GRAPH",
                "issues":["RDF signature or SHACL state changed"]}
    g=Graph().parse(graph_path,format="turtle")
    pages={}
    for node in g.subjects(RDF.type,EX.SourcePage):
        ids=list(g.objects(node,EX.sourcePageId))
        if len(ids)!=1:
            issues.append({"where":str(node),"error":"ambiguous SourcePage ID"})
            continue
        key=str(ids[0])
        if key in pages:
            issues.append({"where":key,"error":"duplicate SourcePage ID"})
        pages[key]=node
    blocks={}
    for node in g.subjects(RDF.type,EX.SourceBlock):
        ids=list(g.objects(node,EX.sourceBlockId))
        if len(ids)!=1:
            issues.append({"where":str(node),"error":"ambiguous SourceBlock ID"})
            continue
        key=str(ids[0])
        if key in blocks:
            issues.append({"where":key,"error":"duplicate SourceBlock ID"})
        blocks[key]=node
    expected_page_ids={f"{keys.sha256}:{p}" for p in keys.seen_pages}
    expected_blocks=keys.seen_blocks
    if set(pages)!=expected_page_ids:
        missing=sorted(expected_page_ids-set(pages))
        unexpected=sorted(set(pages)-expected_page_ids)
        issues.append({"where":"pages","error":"page key set mismatch",
                       "missing":missing[:limit],"unexpected":unexpected[:limit]})
    if set(blocks)!=expected_blocks:
        issues.append({"where":"blocks","error":"block key set mismatch",
                       "missing":sorted(expected_blocks-set(blocks))[:limit],
                       "unexpected":sorted(set(blocks)-expected_blocks)[:limit]})
    wrong_source=wrong_text=wrong_raw=0
    for page in data["pages"]:
        num=page["page_number"]
        page_uri=pages.get(f"{keys.sha256}:{num}")
        for b in page["blocks"]:
            bid=b["block_id"]
            node=blocks.get(bid)
            if node is None or page_uri is None:
                continue
            parents=set(g.objects(node,EX.partOfPage))
            if parents!={page_uri}:
                wrong_source+=1
                if len(issues)<limit:
                    issues.append({"where":bid,"error":"block->page FK mismatch"})
            raw_values=list(g.objects(node,EX.sourceRawText))
            raw_expected=str(b.get("raw_text") or b.get("normalized_text") or "")
            if len(raw_values)!=1 or str(raw_values[0])!=raw_expected:
                wrong_raw+=1
                if len(issues)<limit:
                    issues.append({"where":bid,"error":"raw source text mismatch"})
            labels=list(g.objects(node,EX.labelEn))
            if len(labels)!=1 or not _same_text(labels[0],b.get("normalized_text")):
                wrong_text+=1
                if len(issues)<limit:
                    issues.append({"where":bid,"error":"source block text mismatch",
                                   "rdf":str(labels[0])[:100] if labels else None,
                                   "json":str(b.get("normalized_text"))[:100]})
    return {
        "dataset_id":keys.dataset_id,
        "source_sha256":keys.sha256,
        "status":"PASS" if not issues and not wrong_source and not wrong_text and not wrong_raw else "FAIL",
        "pages":len(keys.seen_pages),
        "blocks":len(keys.seen_blocks),
        "rdf_triples":len(g),
        "block_page_fk_errors":wrong_source,
        "text_mismatches":wrong_text,
        "raw_text_mismatches":wrong_raw,
        "issues":issues[:limit],
    }


def main()->int:
    root=Path("data/datasets")
    entries=[audit_one_source(p) for p in sorted(root.glob("ds-*")) if (p/"dataset.json").is_file()]
    report={"total_sources":len(entries),"pass_count":sum(e["status"]=="PASS" for e in entries),
            "status":"PASS" if entries and all(e["status"]=="PASS" for e in entries) else "FAIL",
            "results":entries}
    out=Path("data/reports/v3_source_readback_integrity.json")
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k!="results"}))
    for entry in entries:
        print(json.dumps({k:v for k,v in entry.items() if k!="issues"}))
    return 0 if report["status"]=="PASS" else 2


if __name__=="__main__":
    raise SystemExit(main())
