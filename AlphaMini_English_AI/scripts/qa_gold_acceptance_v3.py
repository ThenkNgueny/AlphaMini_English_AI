"""Independent, human-reviewed QA acceptance against read-only primary Fuseki.

No auto-generated expected answers can pass this gate. The gold set must
contain >=200 distinct independently APPROVED bilingual questions, reviewed
PDF source-block citations and pinned SHA-256 inventory of all 8 books.
A candidate answer must be complete, source-faithful, correctly scoped, and
include each expected fact; unsupported no-answer responses are rejected.

Use:
 python -m scripts.qa_gold_acceptance_v3 --gold data/gold/v3_qa_gold.json

The output report alone is not a production approval; scripts.acceptance_v3
also requires 630 pages, RDF/source readback and Word Sense adjudication.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from rdflib import Graph

from src.ingestion.grade_collections import build_collections
from src.kb.fuseki_client import FusekiClient
from src.kb.incremental_v3 import file_sha256, mapping_build_sha256
from src.question_answering.grade_collection_scope import build_v3_graph_index
from src.question_answering.service import QAService
from scripts.primary_v3_readonly import (
    require_primary_read_only, PRIMARY_DATASET, PRIMARY_ENDPOINT,
    SOURCE_URI_PREFIX, verify_primary_exact_rdf_readback as verify_exact_rdf_readback,
)
from src.kb.reviewed_staging_validation_v3 import REVIEWED_URI
from src.kb.compile_identity_reviews_v3 import REVIEWED_IDENTITIES_URI


def source_rdf_revisions(sources:dict,*,root:Path=Path("data/rdf/v3/sources"),
                         shapes:Path=Path("ontology/education_shapes.ttl"))->dict:
    """Reject stale RDF even when Dataset JSON itself has not changed."""
    builder=mapping_build_sha256()
    shape_hash=file_sha256(shapes)
    verified={}
    for sha,(_,_,folder) in sorted(sources.items()):
        statefile=root/sha/"state.json"
        rdf_file=root/sha/"source.ttl"
        if not statefile.is_file() or not rdf_file.is_file():
            raise ValueError(f"Missing source RDF for {sha}")
        state=json.loads(statefile.read_text(encoding="utf-8"))
        expected={
            "source_sha256":sha,
            "dataset_sha256":file_sha256(folder/"dataset.json"),
            "mapping_builder_sha256":builder,
            "shapes_sha256":shape_hash,
            "rdf_sha256":file_sha256(rdf_file),
            "shacl_conforms":True,
            "complete_source":True,
        }
        if any(state.get(k)!=v for k,v in expected.items()):
            raise ValueError(f"Stale/invalid RDF version for {sha}")
        if not isinstance(state.get("rdf_triples"),int) or state["rdf_triples"]<=0:
            raise ValueError(f"Invalid RDF triple count for {sha}")
        verified[sha]={
            "rdf_sha256":expected["rdf_sha256"],
            "mapping_builder_sha256":builder,
            "shapes_sha256":shape_hash,
            "rdf_triples":state["rdf_triples"],
        }
    return verified


def qa_code_sha256()->str:
    """Fingerprint NLP understanding, retrieval, answer checking and gold evaluation."""
    paths=(
        "scripts/qa_gold_acceptance_v3.py",
        "src/question_answering/entity_linker.py",
        "src/question_answering/intent_classifier.py",
        "src/question_answering/query_planner.py",
        "src/question_answering/answer_builder.py",
        "src/question_answering/service.py",
        "src/question_answering/verification.py",
        "src/question_answering/grade_collection_scope.py",
    )
    return hashlib.sha256("\n".join(
        p+"="+file_sha256(Path(p)) for p in paths
    ).encode("utf-8")).hexdigest()


def _clean(value:str)->str:
    return " ".join(str(value).casefold().split())


def _test_case_schema(case:dict, sources:dict)->list[str]:
    issues=[]
    if case.get("review_status")!="APPROVED":
        issues.append("NOT_INDEPENDENTLY_APPROVED")
    reviewer=case.get("reviewer")
    if not isinstance(reviewer,str) or len(reviewer.strip())<3 or reviewer.casefold() in {
        "ai","automated","auto","generated","pending",
    }:
        issues.append("MISSING_HUMAN_REVIEWER")
    for key in ("id","question","intent","source_sha256"):
        if not case.get(key):
            issues.append(f"MISSING_{key.upper()}")
    expected=case.get("expected_text")
    negative=case.get("expected_empty") is True
    if negative:
        if expected!=[] or case.get("no_answer_basis")!="PAGE_OUTSIDE_PDF":
            issues.append("INVALID_NO_ANSWER_REFERENCE")
            return issues
    elif not isinstance(expected,list) or not expected or not all(
            isinstance(t,str) and len(t.strip())>=2 for t in expected):
        issues.append("NO_VALID_EXPECTED_FACTS")
        return issues
    if case.get("language") not in ("vi","en"):
        issues.append("MISSING_OR_INVALID_LANGUAGE")
    if case.get("source_sha256") not in sources:
        issues.append("UNKNOWN_SOURCE_SHA")
        return issues
    grade,volume,folder=sources[case["source_sha256"]]
    if (case.get("grade"),case.get("volume"))!=(grade,volume):
        issues.append("WRONG_BOOK_KEY")
    page=case.get("page")
    if type(page)!=int or page<1:
        issues.append("MISSING_PAGE")
    else:
        if not (folder/"dataset.json").is_file():
            issues.append("SOURCE_DATASET_NOT_FOUND")
            return issues
        data=json.loads((folder/"dataset.json").read_text(encoding="utf-8"))
        page_data=next((p for p in data["pages"] if p["page_number"]==page),None)
        if page_data is None:
            # A negative gold question must be demonstrably outside the
            # physical PDF, never a page lost because OCR failed.
            if not negative or page<=data["total_pages"]:
                issues.append("UNPROCESSED_PAGE")
            elif case.get("source_block_ids") not in ([],None):
                issues.append("INVALID_NO_ANSWER_REFERENCE")
        else:
            if negative:
                issues.append("NEGATIVE_GOLD_PAGE_ACTUALLY_EXISTS")
                return issues
            page_digest=hashlib.sha256(json.dumps(
                page_data,sort_keys=True,ensure_ascii=False,
            ).encode("utf-8")).hexdigest()
            if case.get("page_sha256")!=page_digest:
                issues.append("STALE_OR_UNVERIFIED_PAGE_CONTENT")
            eligible={str(b["block_id"]):str(b.get("normalized_text") or "")
                      for b in page_data["blocks"]}
            evidence=case.get("source_block_ids") or []
            if not isinstance(evidence,list) or not evidence:
                issues.append("NO_INDEPENDENT_SOURCE_BLOCK_CITATIONS")
            else:
                if any(e not in eligible for e in evidence):
                    issues.append("INVALID_BLOCK_CITATION")
                elif not any(_clean(text) and _clean(text) in _clean(eligible[e])
                             for text in case.get("expected_text",[])
                             for e in evidence):
                    issues.append("EXPECTED_FACT_NOT_IN_APPROVED_SOURCE_BLOCK")
    if not negative and (not isinstance(case.get("expected_text"),list) or not case["expected_text"]):
        issues.append("NO_EXPECTED_FACTS")
    if any(len(str(x).strip())<2 for x in case.get("expected_text",[])):
        issues.append("EMPTY_EXPECTED_TEXT")
    return issues


def run(gold_path:Path,*,endpoint="http://127.0.0.1:3030",
        dataset="AlphaminiEnglishAi")->dict:
    require_primary_read_only(endpoint,dataset)
    book_catalogue=build_collections()
    sources={}
    for g in book_catalogue["collections"]:
        for b in g["children"]:
            folder=Path("data/datasets")/b["dataset_id"]
            sources[b["source_sha256"]]=(g["grade"],b["volume"],folder)
    if any(not b["physical_dataset_present"] or b["missing_pages"]
           for g in book_catalogue["collections"] for b in g["children"]):
        raise RuntimeError("Gold QA requires complete SHA Dataset pages for every registered PDF")
    source_versions=source_rdf_revisions(sources)
    payload=json.loads(Path(gold_path).read_text(encoding="utf-8"))
    cases=payload.get("cases")
    if not isinstance(cases,list) or len(cases)<200:
        raise ValueError("Need >=200 independently reviewed gold QA cases")
    if payload.get("source_sha_inventory")!=sorted(sources):
        raise ValueError("Gold SHA inventory is missing or stale")
    languages=Counter(c.get("language") for c in cases)
    if languages["vi"]<50 or languages["en"]<50:
        raise ValueError("Gold QA must independently cover at least 50 cases per language")
    if sum(c.get("expected_empty") is True for c in cases)<16:
        raise ValueError("Gold QA must cover at least 16 reviewed no-answer cases")
    if len({c.get("intent") for c in cases})<3:
        raise ValueError("Gold QA must cover at least three question intents")
    if len({c.get("id") for c in cases})!=len(cases):
        raise ValueError("Duplicate gold case IDs")
    if len({c.get("question") for c in cases})!=len(cases):
        raise ValueError("Duplicate gold questions")
    if {c.get("grade") for c in cases}!={1,2,3,4,5}:
        raise ValueError("Gold cases do not cover all five grades")
    if {c.get("source_sha256") for c in cases}!=set(sources):
        raise ValueError("Gold cases do not cover all 8 source books")
    schema_errors={c.get("id",str(n)):_test_case_schema(c,sources)
                   for n,c in enumerate(cases) if _test_case_schema(c,sources)}
    if schema_errors:
        raise ValueError(f"Gold approval/evidence gate FAILED: {str(schema_errors)[:1000]}")
    client=FusekiClient(endpoint=endpoint,dataset=dataset,timeout=75)
    if not client.ping():
        raise ConnectionError("Primary Fuseki unavailable")
    graph_rows=client.query("SELECT DISTINCT ?g WHERE { GRAPH ?g { ?s ?p ?o } }")
    published={b["g"]["value"] for b in graph_rows["results"]["bindings"]}
    # The independently reviewed semantic graph must be part of the same
    # primary Fuseki source graphs, not merely a local Turtle file.
    semantic_report_path=Path("data/reports/semantic_v3_acceptance.json")
    reviewed_ttl=Path("data/rdf/v3/semantic/reviewed_senses.ttl")
    if not semantic_report_path.is_file() or not reviewed_ttl.is_file():
        raise RuntimeError("Human-reviewed WordSense graph is not available for QA acceptance")
    semantic_state=json.loads(semantic_report_path.read_text(encoding="utf-8"))
    if (semantic_state.get("all_source_occurrences_reviewed") is not True
            or semantic_state.get("rdf_sha256")!=file_sha256(reviewed_ttl)):
        raise RuntimeError("Current WordSense review is incomplete/stale")
    if REVIEWED_URI not in published:
        raise RuntimeError("Primary Fuseki lacks the reviewed WordSense graph")
    exact_reviewed=Graph().parse(reviewed_ttl,format="turtle")
    verify_exact_rdf_readback(client,REVIEWED_URI,exact_reviewed)
    identity_unknown_total=sum(
        int(json.loads((Path("data/rdf/v3/sources")/sha/"state.json").read_text(
            encoding="utf-8"
        )).get("mapping_loss",{}).get("identity_unknown_count",0))
        for sha in sources
    )
    reviewed_identity_path=Path("data/rdf/v3/semantic/reviewed_identities.ttl")
    identity_readback_exact=(identity_unknown_total==0)
    if identity_unknown_total>0:
        from src.kb.reviewed_identity_staging_v3 import candidate_identity_resolution
        if REVIEWED_IDENTITIES_URI not in published:
            raise RuntimeError("Primary Fuseki lacks reviewed identity resolutions")
        source_graphs={
            SOURCE_URI_PREFIX+sha:Graph().parse(
                Path("data/rdf/v3/sources")/sha/"source.ttl",format="turtle"
            ) for sha in sources
        }
        decision=candidate_identity_resolution(source_graphs=source_graphs)
        if decision is None:
            raise RuntimeError("Reviewed identity resolution is missing/stale")
        verify_exact_rdf_readback(client,REVIEWED_IDENTITIES_URI,decision[1])
        identity_readback_exact=True
    expected_source_graphs={SOURCE_URI_PREFIX+s for s in sources}
    if not expected_source_graphs.issubset(published):
        raise RuntimeError("Some full-corpus source graphs are missing from primary /AlphaminiEnglishAi")
    for sha,item in source_versions.items():
        # Exact graph equality catches wrong RDF values with the same triple count.
        source_uri=SOURCE_URI_PREFIX+sha
        source_graph=Graph().parse(Path("data/rdf/v3/sources")/sha/"source.ttl",format="turtle")
        if len(source_graph)!=item["rdf_triples"]:
            raise RuntimeError(f"Offline source RDF count mismatch: {sha}")
        verify_exact_rdf_readback(client,source_uri,source_graph)
        observed=client.count_triples(source_uri)
        if observed!=item["rdf_triples"]:
            raise RuntimeError(f"Primary Fuseki RDF count mismatch: {sha}")
    idx=build_v3_graph_index(book_catalogue)
    qa=QAService(fuseki_client=client,graphs=[])
    qa._index=idx
    results=[]
    for c in cases:
        # Avoid conversation-context leaking a prior book/lesson scope.
        qa=QAService(fuseki_client=client,graphs=[])
        qa._index=idx
        answer=qa.ask(c["question"])
        expected_graph=SOURCE_URI_PREFIX+c["source_sha256"]
        selected={g for g in answer.graphs if g.startswith(SOURCE_URI_PREFIX)}
        negative=c.get("expected_empty") is True
        mentioned=bool(re.search(rf"\b{c['page']}\b",answer.answer_text))
        if negative:
            # A non-existent PDF page must not be filled by content from
            # another Grade/Volume; an explicit no-answer is the correct
            # independently reviewed result.
            no_rows=not bool(answer.rows)
            absence=any(term in answer.answer_text.casefold() for term in (
                "không có","chưa có","không tìm thấy","no data",
                "not found","not available","no results",
                "does not contain","outside",
            ))
            check={
                "intent":answer.intent.intent==c["intent"],
                "exact_book_scope":selected.issubset({expected_graph}),
                "answer_behavior":no_rows and absence and answer.error is None,
                "complete":no_rows and absence,
                "faithful":no_rows and absence,
                "expected_facts":True,
                "source_page":mentioned,
            }
        else:
            check={
                "intent":answer.intent.intent==c["intent"],
                "exact_book_scope":selected=={expected_graph},
                "answer_behavior":bool(answer.rows) and answer.error is None,
                "complete":answer.verification is not None and answer.verification.complete,
                "faithful":answer.verification is not None and answer.verification.faithful,
                "expected_facts":all(_clean(t) in _clean(answer.answer_text)
                                     for t in c["expected_text"]),
                "source_page":mentioned,
            }
        results.append({
            "id":c["id"],"grade":c["grade"],"volume":c["volume"],
            "question":c["question"],"checks":check,
            "expected_empty":negative,
            "passed":all(check.values()),
            "issue_codes":answer.verification.issue_codes if answer.verification else [],
            "selected_graphs":list(selected),
        })
    return {
        "primary_fuseki_read_only":True,
        "fuseki_dataset":PRIMARY_DATASET,
        "fuseki_endpoint":PRIMARY_ENDPOINT,
        "isolated_fuseki":False,
        "source_pdf_count":len(sources),
        "source_pdf_page_count":sum(
            child["pdf_total_pages"]
            for group in book_catalogue["collections"] for child in group["children"]
        ),
        "dataset_sha_inventory":sorted(sources),
        "source_graph_revisions":source_versions,
        "reviewed_word_sense_rdf_sha256":file_sha256(reviewed_ttl),
        "reviewed_word_sense_readback_exact":True,
        "reviewed_identity_readback_exact":identity_readback_exact,
        "reviewed_identity_rdf_sha256":(
            file_sha256(reviewed_identity_path) if identity_unknown_total>0 else None
        ),
        "dataset_revisions":{
            folder.name:file_sha256(folder/"dataset.json")
            for _,_,folder in sources.values()
        },
        "gold_sha256":file_sha256(gold_path),
        "qa_code_sha256":qa_code_sha256(),
        "qa_gold_case_count":len(results),
        "qa_gold_cases_passed":sum(r["passed"] for r in results),
        "faithfulness_failures":sum(not r["checks"]["faithful"] for r in results),
        "scope_leakage_failures":sum(not r["checks"]["exact_book_scope"] for r in results),
        "unexpected_no_answer_count":sum(not r["checks"]["answer_behavior"] for r in results),
        "negative_case_count":sum(r["expected_empty"] for r in results),
        "negative_cases_passed":sum(r["expected_empty"] and r["passed"] for r in results),
        "hallucinated_negative_cases":sum(
            r["expected_empty"] and not r["checks"]["answer_behavior"] for r in results
        ),
        "production_modified":False,
        "accepted":all(r["passed"] for r in results),"results":results,
    }


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--gold",type=Path,default=Path("data/gold/v3_qa_gold.json"))
    p.add_argument("--output",type=Path,default=Path("data/reports/qa_v3_full_corpus_acceptance.json"))
    a=p.parse_args()
    report=run(a.gold)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k!="results"},ensure_ascii=False))
    return 0 if report["accepted"] else 2


if __name__=="__main__":
    raise SystemExit(main())
