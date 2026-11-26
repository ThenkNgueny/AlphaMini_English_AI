"""Independent Fuseki acceptance of all printed grade6-12 Unit chapter keys.

Prove Unit→printed title→chapter SourceBlock→SourcePage and Unit→printed
contents entry→SourceBlock, all inside the same physical SHA named graph.
Do not count TOC-only phantoms as instructional Units. No RDF writes.
"""
from collections import defaultdict
import json
from pathlib import Path
import urllib.parse
import urllib.request

from src.ingestion.grade_collections import build_collections

FUSEKI="http://localhost:3030/AlphaminiEnglishAi/query"
OUT=Path("data/reports/grade6_12_verified_unit_chapters_v4.json")


def query_sparql(query: str):
    data=urllib.parse.urlencode({"query":query}).encode("utf8")
    request=urllib.request.Request(
        FUSEKI,data,headers={
            "Accept":"application/sparql-results+json",
            "Content-Type":"application/x-www-form-urlencoded",
        })
    with urllib.request.urlopen(request,timeout=65) as rsp:
        return [
            {name:val["value"] for name,val in binding.items()}
            for binding in json.loads(rsp.read())["results"]["bindings"]
        ]


def verify():
    catalogue=build_collections()
    official={
        "urn:alphamini:kb-v3:source:"+book["source_sha256"]:
            (grade["grade"],book["volume"],book["source_filename"])
        for grade in catalogue["collections"] for book in grade["children"]
        if grade["grade"]>=6
    }
    assert len(official)==8
    values=" ".join("<"+g+">" for g in sorted(official))
    query=f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT DISTINCT ?g ?unitNum ?title ?pg ?titleId ?indexId WHERE {{
 VALUES ?g {{ {values} }}
 GRAPH ?g {{
  ?u a ex:Unit;
     ex:unitNumber ?unitNum;
     ex:unitContentStatus "VERIFIED_CHAPTER";
     ex:unitVerifiedTitle ?title;
     ex:unitTitleSourceBlock ?tb;
     ex:unitIndexSourceBlock ?ib;
     ex:sourcePage ?page.
  ?page a ex:SourcePage; ex:pageNumber ?pg.
  ?tb a ex:SourceBlock; ex:partOfPage ?page; ex:sourceBlockId ?titleId.
  ?ib a ex:SourceBlock; ex:sourceBlockId ?indexId.
  FILTER(?pg>=1)
 }}
}}
ORDER BY ?g ?unitNum ?pg"""
    rows=query_sparql(query)
    actual=defaultdict(dict)
    errors=[]
    for row in rows:
        graph=row["g"]
        if graph not in official:errors.append("Foreign source "+graph);continue
        grade,volume,filename=official[graph]
        number=int(row["unitNum"])
        page=int(row["pg"])
        title=row["title"].strip()
        if not title or page<1 or not (row["titleId"] and row["indexId"]):
            errors.append(f"Incomplete verified Unit {grade}/{volume}/{number}")
            continue
        proposed={
            "grade":grade,"volume":volume,"unit_number":number,
            "source_pdf":filename,"source_graph":graph,
            "title":title,"pdf_start_page":page,
            "title_source_block":row["titleId"],
            "contents_source_block":row["indexId"],
        }
        old=actual[graph].get(number)
        if old and old!=proposed:
            errors.append(f"Conflicting chapter anchor {grade}/{volume}/{number}")
        actual[graph][number]=proposed
    if set(actual)!=set(official):
        errors.append("Missing official source graph(s): "+
                      str(sorted(set(official)-set(actual))))
    # Strong structural source expectation: exact printed contents Unit 1..12
    # or Unit 7..12 as indexed by physically separate books.
    for graph, (grade,volume,_) in official.items():
        numbers=set(actual.get(graph,{}))
        if grade==6:
            expected=set(range(1,7)) if volume==1 else set(range(7,13))
        elif grade in (7,8,9):
            expected=set(range(1,13))
        else:
            expected=set(range(1,11))
        if numbers!=expected:
            errors.append(f"G{grade}V{volume}: verified {sorted(numbers)} != "
                          f"expected printed index {sorted(expected)}")
    output={
        "status":"PASS" if not errors else "NEEDS_SOURCE_REVIEW",
        "physical_books":len(official),
        "chapter_count":sum(len(v) for v in actual.values()),
        "expected_chapter_count":78,
        "source_provenance_complete":not errors,
        "unit_counts_by_book":{
            f"G{grade:02d}V{volume}":len(actual.get(g,{}))
            for g,(grade,volume,_) in official.items()},
        "provenance": [
            item for graph in sorted(actual)
            for item in (actual[graph][k] for k in sorted(actual[graph]))
        ],
        "errors":errors,
        "index_only_phantom_is_not_instructional_unit":True,
    }
    OUT.parent.mkdir(parents=True,exist_ok=True)
    OUT.write_text(json.dumps(output,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print("UPPER_GRADE_UNIT_VERIFICATION",output["status"],
          "CHAPTERS",output["chapter_count"],
          "BOOKS",output["physical_books"],
          "ERRORS",errors[:6],flush=True)
    if output["status"]!="PASS":
        raise RuntimeError("Upper grade Unit chapter map needs review.")
    return output


if __name__=="__main__":
    verify()
