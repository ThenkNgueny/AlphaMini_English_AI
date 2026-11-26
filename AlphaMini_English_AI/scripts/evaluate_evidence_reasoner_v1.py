"""Isolated read-only ontology rule smoke on SHA-pinned materialized Source RDF.

Reports real evidence counts and exact proof verification without publishing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from rdflib import Graph
from src.ontology.evidence_reasoner_v1 import derive_verified

ROOT = Path(__file__).resolve().parents[1]

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--limit", type=int, default=2)
    args = p.parse_args()
    registry = json.loads((ROOT/"data/collections/official_sources.json").read_text("utf8"))
    results = []
    for src in registry["sources"][:max(0,args.limit)]:
        sha=src["source_sha256"]
        path=ROOT/"data/rdf/v3/sources"/sha/"source.ttl"
        if not path.is_file():
            results.append({"source_sha256":sha,"status":"MISSING_RDF","verified":False})
            continue
        raw=path.read_bytes()
        graph=Graph().parse(data=raw,format="turtle")
        before=len(graph)
        inferred,proofs,issues=derive_verified(graph)
        assert len(graph)==before and len(inferred)==len(proofs)
        assert all(all(prem in graph for prem in proof.premises) for proof in proofs)
        results.append({"source_sha256":sha,"rdf_sha256":hashlib.sha256(raw).hexdigest(),
                        "original_triples":before,"shadow_inferred_triples":len(inferred),
                        "proofs_verified":len(proofs),"issues":issues[:25],
                        "issues_count":len(issues),"status":"READ_ONLY_PROOFS_VERIFIED"})
    out={"status":"ISOLATED_MACHINE_LOGIC_SMOKE_NOT_GOLD","sources":results,
         "production_fuseki_modified":False,"rules":"R1/R2/R3 typed evidence-only; no inverse inference"}
    path=ROOT/"data/reports/qa/evidence_reasoner_isolated_smoke_v1.json"
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n","utf8")
    print(json.dumps({"status":out["status"],"results":[{k:v for k,v in r.items()
          if k in ("source_sha256","original_triples","shadow_inferred_triples","proofs_verified","issues_count","status")}
          for r in results]},ensure_ascii=False))
    if any(r["status"]!="READ_ONLY_PROOFS_VERIFIED" for r in results):
        raise SystemExit(1)
if __name__=="__main__":
    main()
