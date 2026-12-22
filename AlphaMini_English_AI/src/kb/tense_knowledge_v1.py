"""Publish 12 AI-reviewed, user-supplied tense paradigms as a separate linked KG.

No assertion here is "printed in Global Success": the user provided 12
formula groups and we normalized them. Links to source GrammarPoint/Unit nodes
are added ONLY when a current registered SourceBlock explicitly names the
same tense. Neither source graphs nor the published ontology are mutated.

Graph ownership: urn:alphamini:kb-v3:grammar:tenses12:curated:v1
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import DCTERMS, RDF, RDFS, SKOS, XSD

from src.kb.fuseki_client import FusekiClient
from src.rag.kb_adapter import KBDataReader
from src.ingestion.grade_collections import runtime_collections

ROOT=Path(__file__).resolve().parents[2]
CURATION=ROOT/"data/curation/grammar_tenses_12_v1.json"
GRAPH_URI="urn:alphamini:kb-v3:grammar:tenses12:curated:v1"
TG=Namespace("urn:alphamini:grammar:v1:")
KG=Namespace("https://alphamini.edu.vn/ontology#")
MANIFEST=TG["manifest/tenses12-v1"]
FORM_KEYS=("affirmative","negative","interrogative")
GROUPS=("present","past","future")
FAMILIES=("simple","continuous","perfect","perfect-continuous")
TENSE_FAMILY_LABELS={
    "simple":("Nhóm thì đơn","Simple"),
    "continuous":("Nhóm thì tiếp diễn","Continuous"),
    "perfect":("Nhóm thì hoàn thành","Perfect"),
    "perfect-continuous":("Nhóm thì hoàn thành tiếp diễn","Perfect Continuous"),
}

SOURCE_GRAPH=re.compile(r"^urn:alphamini:kb-v3:source:([0-9a-f]{64})$")
# Reject entries such as "Present simple vs past simple" or an OCR fragment
# that merely contains a tense name in a different grammatical construction.
def normalize_rule(raw: str) -> str:
    compact="".join(re.findall(r"[a-z]+",str(raw).casefold()))
    if compact.startswith("grammarthe"):
        compact=compact[len("grammarthe"):]
    elif compact.startswith("grammar"):
        compact=compact[len("grammar"):]
    return compact


def _expected_slugs() -> tuple[str,...]:
    return tuple(f"{a}-{b}" for a in GROUPS for b in FAMILIES)


def load_curated() -> dict:
    doc=json.loads(CURATION.read_text(encoding="utf-8"))
    rows=doc.get("entries")
    if (doc.get("schema")!="alphamini.curated_grammar_tenses.v1"
            or doc.get("provenance",{}).get("review")!="AI_REVIEWED_NOT_TEACHER_GOLD"
            or doc.get("provenance",{}).get("textbook_verified") is not False
            or not isinstance(rows,list) or len(rows)!=12):
        raise ValueError("Curated 12-tense source/provenance invalid")
    by_slug={row.get("slug"):row for row in rows}
    if set(by_slug)!=set(_expected_slugs()):
        raise ValueError("Missing, duplicate or unknown tense")
    if doc.get("expected_tenses")!=12 or doc.get("expected_main_forms")!=36 or doc.get("expected_be_forms")!=6:
        raise ValueError("Declared form count does not match catalog")
    for row in rows:
        slug=row["slug"]
        if (slug!=row["group"]+"-"+slug.split("-",1)[1]
                or row["group"] not in GROUPS
                or not row.get("label_en") or not row.get("label_vi")
                or any(not isinstance(row.get("main",{}).get(k),str)
                       or not row["main"][k] for k in FORM_KEYS)):
            raise ValueError("Incomplete tense " + slug)
        be=row.get("be")
        if be is not None and (slug not in ("present-simple","past-simple")
                                or not isinstance(be,dict)
                                or any(not isinstance(be.get(k),str) or not be[k]
                                       for k in FORM_KEYS)):
            raise ValueError("Incorrect to-be variant " + slug)
        if be is None and slug in ("present-simple","past-simple"):
            raise ValueError("Missing to-be variant " + slug)
    return doc


def active_sources(reader: KBDataReader | None=None) -> dict[str,object]:
    reader=reader or KBDataReader()
    sources={}
    for group in runtime_collections().get("collections",()):
        grade=group.get("grade")
        for item in group.get("children",()):
            if item.get("status")!="COMPLETE":continue
            vol=item.get("volume")
            if not (isinstance(grade,int) and isinstance(vol,int)):continue
            try:
                source=reader.registered_source(grade,vol)
            except (ValueError,OSError):
                continue
            sources["urn:alphamini:kb-v3:source:"+source.source_sha256]=source
    return sources


def _rows(data: dict) -> list[dict]:
    return [{k:v.get("value") for k,v in item.items()}
            for item in data.get("results",{}).get("bindings",[])]


def source_tense_alignments(client: FusekiClient, *, reader: KBDataReader | None=None) -> dict[str,list[dict]]:
    """Exact-title + live current source graph + typed Unit + PDF block proof."""
    reader=reader or KBDataReader()
    current=active_sources(reader)
    query="""PREFIX kg: <https://alphamini.edu.vn/ontology#>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
SELECT DISTINCT ?g ?point ?rule ?unit ?block ?page WHERE {
  GRAPH ?g {
    ?point rdf:type kg:GrammarPoint ;
           kg:grammarRule ?rule ;
           kg:relatedTo ?unit ;
           kg:sourceBlock ?block ;
           kg:sourcePage ?page .
    ?unit rdf:type kg:Unit .
  }
  FILTER(STRSTARTS(STR(?g), "urn:alphamini:kb-v3:source:"))
}"""
    candidates=_rows(client.query(query))
    by={}
    # Independently prove each declared GrammarPoint against the physical
    # dataset (not just RDF's claim that a SourceBlock exists).
    page_index={}
    for row in candidates:
        g=row.get("g","")
        if g not in current:continue
        name=normalize_rule(row.get("rule",""))
        slug=next((s for s in _expected_slugs() if name==s.replace("-","")),None)
        if not slug:continue
        match=SOURCE_GRAPH.fullmatch(g)
        if not match:continue
        point=row.get("point","")
        unit=row.get("unit","")
        block=row.get("block","")
        pageuri=row.get("page","")
        if not all(x.startswith(("https://alphamini.edu.vn/resource/","urn:alphamini:source:"))
                   for x in (point,unit,block,pageuri)):
            continue
        page_match=re.search(r":page:(\d{4,5})$",pageuri)
        blockid=block.rsplit(":block:",1)[-1]
        if not page_match or not re.fullmatch(r"d[0-9a-f]{24}-p\d{4}-b\d{4}",blockid):
            continue
        source=current[g]
        if g not in page_index:
            doc=reader._dataset(source)
            page_index[g]={
              int(p["page_number"]):list(p["blocks"]) for p in doc["pages"]
            }
        page=int(page_match.group(1))
        page_blocks=page_index[g].get(page,[])
        anchored=next((i for i,b in enumerate(page_blocks)
                       if b["block_id"]==blockid),None)
        if anchored is None:
            continue
        anchor=page_blocks[anchored]
        printed=str(anchor.get("normalized_text") or "")
        if printed!=row["rule"]:
            # The original PDF often splits a curriculum chart cell:
            # block 14="Grammar:", block 15="Present simple".
            # RDF may have joined those two adjacent, same-column blocks.
            # Require the exact named tense in the NEXT 5 source blocks,
            # physically below and aligned to the header. Reject unrelated
            # separate-column examples and multi-tense OCR passages.
            if normalize_rule(printed)!="":
                continue
            box=anchor.get("bbox") or (anchor.get("layout") or {}).get("bbox")
            if not box or len(box)<4:
                continue
            accepted=False
            for follower in page_blocks[anchored+1:anchored+7]:
                neighbor=str(follower.get("normalized_text") or "")
                neighbor_name=normalize_rule(neighbor)
                if neighbor_name.startswith("the"):
                    neighbor_name=neighbor_name[3:]
                if neighbor_name!=slug.replace("-",""):
                    continue
                other=follower.get("bbox") or (follower.get("layout") or {}).get("bbox")
                if (other and len(other)>=4 and abs(float(other[0])-float(box[0]))<90
                        and 5<=float(other[1])-float(box[1])<130):
                    accepted=True
                    break
            if not accepted:
                continue
        by.setdefault(slug,[]).append(dict(row,grade=source.grade,volume=source.volume,pdf_page=page))
    return {slug:sorted({(x["point"],x["g"]):x for x in value}.values(),
                        key=lambda x:(x["grade"],x["volume"],x["pdf_page"],x["point"]))
            for slug,value in by.items()}


def build_graph(curated: dict, alignments: dict[str,list[dict]]) -> Graph:
    graph=Graph()
    for prefix,namespace in (
        ("tg",TG),("kg",KG),("rdf",RDF),("rdfs",RDFS),("skos",SKOS),("dcterms",DCTERMS),
    ):graph.bind(prefix,namespace)
    graph.add((TG.TenseFamily,RDF.type,RDFS.Class))
    graph.add((TG.TenseParadigm,RDF.type,RDFS.Class))
    graph.add((TG.FormulaVariant,RDF.type,RDFS.Class))
    graph.add((TG.GrammarTopicAlignment,RDF.type,RDFS.Class))
    graph.add((TG.KnowledgeCatalog,RDF.type,RDFS.Class))
    graph.add((TG.Notation,RDF.type,RDFS.Class))
    # Declare vocabulary semantics for ontology browsing and inferencing.
    # Properties touching published GrammarPoint/Unit nodes are asserted
    # only inside our separate overlay named graph.
    for prop,domain,range_type in (
        (TG.hasTense,TG.KnowledgeCatalog,TG.TenseParadigm),
        (TG.hasTenseFamily,TG.KnowledgeCatalog,TG.TenseFamily),
        (TG.hasFamilyTense,TG.TenseFamily,TG.TenseParadigm),
        (TG.inTenseFamily,TG.TenseParadigm,TG.TenseFamily),
        (TG.hasVariant,TG.TenseParadigm,TG.FormulaVariant),
        (TG.topicAttestedBy,TG.TenseParadigm,TG.GrammarTopicAlignment),
        (TG.hasSupplementalTenseParadigm,KG.GrammarPoint,TG.TenseParadigm),
        (TG.topic,TG.GrammarTopicAlignment,TG.TenseParadigm),
        (TG.sourceGrammarPoint,TG.GrammarTopicAlignment,KG.GrammarPoint),
        (TG.curriculumUnit,TG.GrammarTopicAlignment,KG.Unit),
        (TG.affirmative,TG.FormulaVariant,XSD.string),
        (TG.negative,TG.FormulaVariant,XSD.string),
        (TG.interrogative,TG.FormulaVariant,XSD.string),
        (TG.variantKind,TG.FormulaVariant,XSD.string),
    ):
        graph.add((prop,RDF.type,RDF.Property))
        graph.add((prop,RDFS.domain,domain))
        graph.add((prop,RDFS.range,range_type))
    graph.add((MANIFEST,RDF.type,TG.KnowledgeCatalog))
    graph.add((MANIFEST,TG.catalogVersion,Literal("1")))
    graph.add((MANIFEST,TG.reviewStatus,Literal("AI_REVIEWED_NOT_TEACHER_GOLD")))
    graph.add((MANIFEST,TG.textbookVerified,Literal(False,datatype=XSD.boolean)))
    graph.add((MANIFEST,TG.entriesCount,Literal(12,datatype=XSD.integer)))
    graph.add((MANIFEST,TG.sourceKind,Literal("USER_SUPPLIED_FORMULAS_NORMALIZED")))
    for abbr,definition in curated["conventions"].items():
        convention=TG["notation/"+abbr]
        graph.add((convention,RDF.type,TG.Notation))
        graph.add((convention,RDFS.label,Literal(abbr)))
        graph.add((convention,SKOS.definition,Literal(definition,lang="vi")))
        graph.add((MANIFEST,TG.hasNotation,convention))
    for family in FAMILIES:
        family_node=TG["family/"+family]
        label_vi,label_en=TENSE_FAMILY_LABELS[family]
        graph.add((family_node,RDF.type,TG.TenseFamily))
        graph.add((family_node,SKOS.prefLabel,Literal(label_vi,lang="vi")))
        graph.add((family_node,SKOS.prefLabel,Literal(label_en,lang="en")))
        graph.add((family_node,TG.familyKey,Literal(family)))
        graph.add((family_node,TG.reviewStatus,Literal("AI_REVIEWED_NOT_TEACHER_GOLD")))
        graph.add((family_node,DCTERMS.source,MANIFEST))
        graph.add((MANIFEST,TG.hasTenseFamily,family_node))
    for row in curated["entries"]:
        slug=row["slug"]
        tense=TG["tense/"+slug]
        graph.add((tense,RDF.type,TG.TenseParadigm))
        graph.add((tense,SKOS.prefLabel,Literal(row["label_en"],lang="en")))
        graph.add((tense,SKOS.prefLabel,Literal(row["label_vi"],lang="vi")))
        graph.add((tense,TG.tenseKey,Literal(slug)))
        graph.add((tense,TG.timeGroup,Literal(row["group"])))
        family=slug.split("-",1)[1]
        family_node=TG["family/"+family]
        graph.add((tense,TG.inTenseFamily,family_node))
        graph.add((family_node,TG.hasFamilyTense,tense))
        graph.add((tense,TG.reviewStatus,Literal("AI_REVIEWED_NOT_TEACHER_GOLD")))
        graph.add((tense,TG.textbookVerified,Literal(False,datatype=XSD.boolean)))
        graph.add((tense,DCTERMS.source,MANIFEST))
        graph.add((tense,SKOS.scopeNote,Literal(row["note"],lang="vi")))
        graph.add((MANIFEST,TG.hasTense,tense))
        for kind in ("main","be"):
            values=row.get(kind)
            if not values:continue
            variant=TG["variant/"+slug+"/"+kind]
            graph.add((tense,TG.hasVariant,variant))
            graph.add((variant,RDF.type,TG.FormulaVariant))
            graph.add((variant,TG.variantKind,Literal("lexical-verb" if kind=="main" else "to-be")))
            for key in FORM_KEYS:graph.add((variant,TG[key],Literal(values[key])))
            graph.add((variant,TG.reviewStatus,Literal("AI_REVIEWED_NOT_TEACHER_GOLD")))
        for count,source in enumerate(alignments.get(slug,[]),1):
            # The alignment attests ONLY that the curriculum contains the
            # *topic*, not that this formula is copied from the page.
            relation=TG["alignment/"+slug+"/"+str(count)]
            sourcepoint=URIRef(source["point"])
            sourceunit=URIRef(source["unit"])
            graph.add((relation,RDF.type,TG.GrammarTopicAlignment))
            graph.add((relation,TG.topic,tense))
            graph.add((relation,TG.sourceGrammarPoint,sourcepoint))
            graph.add((relation,TG.curriculumUnit,sourceunit))
            graph.add((relation,TG.sourceGraph,URIRef(source["g"])))
            graph.add((relation,TG.sourceBlock,URIRef(source["block"])))
            graph.add((relation,TG.sourcePage,URIRef(source["page"])))
            graph.add((relation,TG.originalHeading,Literal(source["rule"])))
            graph.add((relation,TG.gradeNumber,Literal(source["grade"],datatype=XSD.integer)))
            graph.add((relation,TG.volumeNumber,Literal(source["volume"],datatype=XSD.integer)))
            graph.add((relation,TG.pdfPage,Literal(source["pdf_page"],datatype=XSD.integer)))
            graph.add((relation,TG.linkScope,Literal("TOPIC_ONLY_FORMULA_NOT_PRINTED_VERBATIM")))
            graph.add((tense,TG.topicAttestedBy,relation))
            graph.add((sourcepoint,TG.hasSupplementalTenseParadigm,tense))
    return graph


def _binding_value(row: dict,key: str) -> str | None:
    return (row.get(key) or {}).get("value")


def query_tense(client: FusekiClient, slug: str) -> dict | None:
    """Readback scoped exclusively to the additive curated graph."""
    if slug not in _expected_slugs():return None
    tense=TG["tense/"+slug]
    q=f"""PREFIX tg: <urn:alphamini:grammar:v1:>
SELECT ?variant ?kind ?yes ?no ?question WHERE {{
 GRAPH <{GRAPH_URI}> {{
  <{tense}> a tg:TenseParadigm ; tg:hasVariant ?variant .
  ?variant tg:variantKind ?kind ; tg:affirmative ?yes ;
    tg:negative ?no ; tg:interrogative ?question .
 }}
}} ORDER BY ?kind"""
    rows=_rows(client.query(q))
    if not rows:return None
    return {"slug":slug,
            "forms":{row["kind"]:{
                "affirmative":row["yes"],"negative":row["no"],
                "interrogative":row["question"]}
                     for row in rows}}
