"""Read-only preflight before promoting 3 user-approved OCR fixes to Fuseki.

A one-cell OCR change can produce inconsistent lexical entities if only ex:labelEn
is updated. This enumerates affected source and lexical RDF triples, and blocks
unsafe direct primary-graph modifications.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import requests

from scripts.execute_ocr_gold_audit_v3 import OUTPUT,ROOT,load,atomic_json

ENDPOINT="http://127.0.0.1:3030/AlphaminiEnglishAi/query"

def query(sparql):
    result=requests.get(ENDPOINT,params={"query":sparql},
                        headers={"Accept":"application/sparql-results+json"},timeout=20)
    result.raise_for_status()
    return result.json()["results"]["bindings"]

def audit():
    proposals=load(OUTPUT/"p0_machine_repair_proposals_v1.json")["proposals"]
    edit=next(p for p in proposals if p["kind"]=="OCR_BLOCK_TEXT_SPACING_CORRECTION")
    sha=edit["source_sha256"]
    graph_uri="urn:alphamini:kb-v3:source:"+sha
    bid=edit["source_block_ids"][0]
    # Explicit source restriction and exact immutable sourceblock; do not rely
    # on unguarded text replacements or inferred ontology equivalences.
    q=f'''PREFIX ex: <https://alphamini.edu.vn/ontology#>
       SELECT ?g ?s ?p ?o WHERE {{
         GRAPH ?g {{ ?s ?p ?o FILTER(isLiteral(?o) && STR(?o)="akite") }}
       }} LIMIT 100'''
    data=query(q)
    properties=[]
    for x in data:
        properties.append({
            "named_graph":x["g"]["value"],
            "subject":x["s"]["value"],"predicate":x["p"]["value"],
            "literal":x["o"]["value"],
        })
    source_entries=[x for x in properties if x["named_graph"]==graph_uri]
    lexical_entries=[x for x in properties if x["named_graph"]==
                     "urn:alphamini:kb-v3:lexical-form-links"]
    if len(source_entries)!=5 or len(lexical_entries)!=2:
        raise ValueError("FUSEKI_DOWNSTREAM_DEPENDENCIES_CHANGED_OR_NOT_LOADED")
    needed={x["predicate"].rsplit("#",1)[-1] for x in properties}
    if not {"label","labelEn","prefLabel","sourceRawText","normalizedLexicalForm"}.issubset(needed):
        raise ValueError("EXPECTED_RDF_PROPERTIES_ABSENT")
    if not any(bid in x["subject"] for x in source_entries):
        raise ValueError("EXACT_SOURCE_BLOCK_NOT_FOUND")
    verified_units=[]
    reg=load(ROOT/"data/collections/official_sources.json")["sources"]
    for grade,volume,number in ((4,1,10),(5,2,20)):
        source=next(s for s in reg if (s["grade"],s["volume"])==(grade,volume))
        src="urn:alphamini:kb-v3:source:"+source["source_sha256"]
        q=f'''PREFIX ex: <https://alphamini.edu.vn/ontology#>
        SELECT ?title WHERE {{
          GRAPH <{src}> {{
            ?u a ex:Unit ; ex:unitNumber {number} ;
               ex:unitVerifiedTitle ?title .
          }}
        }} LIMIT 2'''
        vals=query(q)
        if vals and vals[0]["title"]["value"]!="Our summer holidays":
            raise ValueError("LIVE_UNIT_TITLE_CONTRADICTS_PDF_VISUAL_OBSERVATION")
        verified_units.append({
            "grade":grade,"volume":volume,"unit_number":number,
            "KB_unit_title_verified_query":vals[0]["title"]["value"] if vals else None,
        })
    impact={
        "schema_version":2,
        "status":"PRODUCTION_PROMOTION_BLOCKED_UNTIL_CROSS_GRAPH_LEXICAL_REKEY_VALIDATED",
        "source_sha256":sha,
        "source_block_id":bid,
        "corrected_OCR_proposed":"a kite",
        "raw_original_OCR_to_preserve":"akite",
        "impacted_named_graphs":sorted({x["named_graph"] for x in properties}),
        "impacted_literal_triples":len(properties),
        "source_graph_literal_triples":len(source_entries),
        "lexical_graph_literal_triples":len(lexical_entries),
        "source_vocabulary_resource_to_reconcile":"GS-VOCAB-akite",
        "lexical_resource_form_key_rebuild_required":True,
        "sourceRawText_preservation_required":True,
        "unit_title_source_graph_queries":verified_units,
        "direct_production_single_property_replacement_safe":False,
        "production_source_graph_changed":False,
        "production_lexical_graph_changed":False,
        "no_update_endpoint_called":True,
        "details":properties,
        "next_promotion_requirements":[
            "Snapshot named source graph AND lexical-form-links graph before any write",
            "Regenerate vocabulary lexical resource identity and links from reviewed Dataset",
            "Preserve ex:sourceRawText with original OCR for audit",
            "Validate SHACL, re-run all affected competency questions and QA/RAG three arms",
            "Publish as a single rollback-capable migration only after consistency checks",
        ],
    }
    atomic_json(OUTPUT/"p0_fuseki_promotion_impact_v2.json",impact)
    return impact

if __name__=="__main__":
    result=audit()
    print(json.dumps({k:v for k,v in result.items() if k!="details"},
                     ensure_ascii=False,indent=2))
