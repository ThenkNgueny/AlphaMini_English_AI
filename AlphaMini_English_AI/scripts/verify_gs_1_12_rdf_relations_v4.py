"""Live Fuseki structural FK/OWL cross-graph acceptance for 16 Global Success books.

Read-only SPARQL checks; no RDF mutations. All constraints checked for
source pages, blocks, UnitSection/Unit/printed chapter title, lexical links
and Book↔Grade graph catalogue. Output stays an explicit acceptance report,
not a claim that OCR or semantic WordSense content is reviewed.
"""
import json
from pathlib import Path
import time
import urllib.parse
import urllib.request
from src.ingestion.grade_collections import build_collections

FUSEKI="http://localhost:3030/AlphaminiEnglishAi/query"
OUTPUT=Path("data/reports/gs_1_12_rdf_relations_acceptance_v4.json")
PREFIX="""PREFIX ex: <https://alphamini.edu.vn/ontology#>
PREFIX owl: <http://www.w3.org/2002/07/owl#>
"""
SOURCE='FILTER(STRSTARTS(STR(?g),"urn:alphamini:kb-v3:source:"))'

CHECKS={
 "source_book_graphs":f"""SELECT (COUNT(DISTINCT ?g) AS ?value) WHERE {{
   GRAPH ?g {{ ?book a ex:Book . }} {SOURCE}
 }}""",
 "source_pages":f"""SELECT (COUNT(?p) AS ?value) WHERE {{
   GRAPH ?g {{ ?p a ex:SourcePage . }} {SOURCE}
 }}""",
 "source_blocks":f"""SELECT (COUNT(?b) AS ?value) WHERE {{
   GRAPH ?g {{ ?b a ex:SourceBlock . }} {SOURCE}
 }}""",
 "unit_sections":f"""SELECT (COUNT(?sec) AS ?value) WHERE {{
   GRAPH ?g {{ ?sec a ex:UnitSection . }} {SOURCE}
 }}""",
 "orphan_source_blocks":f"""SELECT (COUNT(?b) AS ?value) WHERE {{
   GRAPH ?g {{
     ?b a ex:SourceBlock.
     FILTER NOT EXISTS {{ ?b ex:partOfPage ?pg . ?pg a ex:SourcePage }}
   }} {SOURCE}
 }}""",
 "unit_sections_missing_source_fk":f"""SELECT (COUNT(?sec) AS ?value) WHERE {{
   GRAPH ?g {{
     ?sec a ex:UnitSection .
     FILTER NOT EXISTS {{
       ?sec ex:partOfUnit ?u; ex:sourceBlock ?b; ex:sourcePage ?p.
       ?u a ex:Unit.
       ?b a ex:SourceBlock; ex:partOfPage ?p.
       ?p a ex:SourcePage.
     }}
   }} {SOURCE}
 }}""",
 "source_owl_sameas":f"""SELECT (COUNT(?left) AS ?value) WHERE {{
   GRAPH ?g {{ ?left owl:sameAs ?right. }} {SOURCE}
 }}""",
 "lexical_owl_sameas":"""SELECT (COUNT(?a) AS ?value) WHERE {
   GRAPH <urn:alphamini:kb-v3:lexical-form-links> { ?a owl:sameAs ?b }
 }""",
 "grade_entities":"""SELECT (COUNT(DISTINCT ?grade) AS ?value) WHERE {
   GRAPH <urn:alphamini:kb-v3:grade-catalogue> { ?grade a ex:Grade }
 }""",
 "book_catalogue_links":"""SELECT (COUNT(DISTINCT ?book) AS ?value) WHERE {
   GRAPH <urn:alphamini:kb-v3:grade-catalogue> {
     ?grade a ex:Grade; ex:hasBook ?book.
     ?book a ex:Book; ex:partOfGrade ?grade
   }
 }""",
 "lexical_form_count":"""SELECT (COUNT(DISTINCT ?form) AS ?value) WHERE {
   GRAPH <urn:alphamini:kb-v3:lexical-form-links> {
     ?form a ex:LexicalForm
   }
 }""",
 "lexical_evidence_count":"""SELECT (COUNT(DISTINCT ?e) AS ?value) WHERE {
   GRAPH <urn:alphamini:kb-v3:lexical-form-links> {
     ?e a ex:LexicalEvidence
   }
 }""",
}


def sparql(query):
    req=urllib.request.Request(FUSEKI,
        data=urllib.parse.urlencode({"query":PREFIX+query}).encode(),
        headers={"Content-Type":"application/x-www-form-urlencoded",
                 "Accept":"application/sparql-results+json"})
    with urllib.request.urlopen(req,timeout=90) as r:
        d=json.loads(r.read())
    return int(d["results"]["bindings"][0]["value"]["value"])


def audit():
    started=time.monotonic()
    counts={}
    for name,query in CHECKS.items():
        counts[name]=sparql(query)
        print("RELATION_AUDIT",name,counts[name],flush=True)
    reg=build_collections()
    expected_pages=sum(
        len(x["processed_pages"]) for c in reg["collections"]
        for x in c["children"])
    expected_blocks=0
    for grade in reg["collections"]:
        for book in grade["children"]:
            content=json.loads(
                (Path("data/datasets")/book["dataset_id"]/"dataset.json")
                .read_text("utf8"))
            expected_blocks+=sum(len(p["blocks"]) for p in content["pages"])
    requirements={
        "source_book_graphs":16,
        "source_pages":expected_pages,
        "source_blocks":expected_blocks,
        "orphan_source_blocks":0,
        "unit_sections_missing_source_fk":0,
        "source_owl_sameas":0,
        "lexical_owl_sameas":0,
        "grade_entities":12,
        "book_catalogue_links":16,
    }
    failure=[
        f"{field}: expected {expected}, got {counts.get(field)}"
        for field,expected in requirements.items()
        if counts.get(field)!=expected
    ]
    if counts["unit_sections"]<1175:
        failure.append("Fewer UnitSections than last accepted baseline")
    # Comparing with an *old* corpus count is invalid after OCR quality
    # gates quarantine malformed surface forms (e.g. "(1)", stray OCR).
    # Validate current published counts against the SHACL-accepted, SHA-
    # addressed lexical index instead, and require all 16 physical sources.
    semantic_dir=Path("data/rdf/v3/semantic")
    semantic_state=json.loads(
        (semantic_dir/"state.json").read_text(encoding="utf8"))
    from src.kb.incremental_v3 import file_sha256
    if (semantic_state.get("shacl_conforms") is not True
            or semantic_state.get("source_datasets")!=16
            or semantic_state.get("rdf_sha256")!=file_sha256(
                semantic_dir/"lexical_forms.ttl")):
        failure.append("Lexical snapshot stale/incomplete/unvalidated")
    for key,metric in (("lexical_form_count","distinct_lexical_forms"),
                       ("lexical_evidence_count","lexical_evidence_occurrences")):
        if counts[key]!=semantic_state.get(metric):
            failure.append(
                f"{key}: RDF count {counts[key]} disagrees with "
                f"validated lexical state {semantic_state.get(metric)}")
    result={
        "status":"PASS" if not failure else "FAIL",
        "dataset":"/AlphaminiEnglishAi",
        "counts":counts,
        "expected":requirements,
        "failures":failure,
        "duration_sec":round(time.monotonic()-started,1),
        "limitations":"These tests verify structural keys and SPARQL graph links, not OCR spelling correctness, human WordSense approval, or textbook interpretation.",
    }
    OUTPUT.parent.mkdir(parents=True,exist_ok=True)
    OUTPUT.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",
                      encoding="utf8")
    print("RELATIONS_ACCEPTANCE",result["status"],"FAILURES",failure,flush=True)
    if failure:
        raise RuntimeError("; ".join(failure))
    return result


if __name__=="__main__":
    audit()
