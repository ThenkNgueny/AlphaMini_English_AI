"""A previously truncated 80-char source label must be preserved in v3."""
from types import SimpleNamespace
from rdflib import Graph, Literal, Namespace, RDF, URIRef
from rdflib.namespace import SKOS, XSD

from src.kb.identity_keys_v3 import add_source_key_triples
from src.kb.unit_labels_v3 import complete_numeric_unit_labels

EX=Namespace("https://alphamini.edu.vn/ontology#")


def test_source_evidence_not_cut_to_80_characters():
    sha="a"*64
    bid="d"+sha[:24]+"-p0001-b0001"
    full="The boy is talking about his school. " * 5
    block_uri=URIRef("urn:proof:block")
    page_uri=URIRef("urn:proof:page")
    data={
        "dataset_id":"ds-"+sha[:16],"source_sha256":sha,
        "total_pages":1,"total_blocks":1,
        "pages":[{"page_number":1,"block_count":1,"blocks":[{
            "block_id":bid,"normalized_text":full,
            "raw_text":"RAW "+full,"source_page":1,"document_id":sha,
            "provenance":{"source_sha256":sha,"page_number":1}
        }]}]
    }
    graph=Graph()
    graph.add((block_uri,RDF.type,EX.SourceBlock))
    graph.add((block_uri,EX.labelEn,Literal(full[:80],lang="en")))
    graph.add((block_uri,SKOS.prefLabel,Literal(full[:80])))
    graph.add((page_uri,RDF.type,EX.SourcePage))
    provenance=SimpleNamespace(
        page_uri_by_number={1:page_uri},
        block_uri_by_id={bid:block_uri},
    )
    add_source_key_triples(graph,data,provenance)
    assert list(graph.objects(block_uri,EX.labelEn))==[Literal(full,lang="en")]
    assert list(graph.objects(block_uri,SKOS.prefLabel))==[Literal(full,datatype=XSD.string)]
    assert list(graph.objects(block_uri,EX.sourceRawText))==[Literal("RAW "+full,datatype=XSD.string)]


def test_single_numeric_unit_label_without_topic_fabrication():
    node=URIRef("urn:grade3:book2:unit20")
    graph=Graph()
    graph.add((node,RDF.type,EX.Unit))
    graph.add((node,EX.unitNumber,Literal(20)))
    result=complete_numeric_unit_labels(graph)
    assert result["numeric_unit_label_fallbacks"]==1
    assert list(graph.objects(node,EX.labelVi))==[Literal("Bài 20")]
    assert list(graph.objects(node,EX.labelViTranslationStatus))==[Literal("UNIT_NUMBER_ONLY")]


def test_real_vietnamese_unit_title_never_replaced_with_numeric_fallback():
    node=URIRef("urn:grade3:book2:unit20")
    graph=Graph()
    graph.add((node,RDF.type,EX.Unit))
    graph.add((node,EX.unitNumber,Literal(20)))
    graph.add((node,EX.labelVi,Literal("Chủ đề đã được xác thực")))
    result=complete_numeric_unit_labels(graph)
    assert result["numeric_unit_label_fallbacks"]==0
    assert list(graph.objects(node,EX.labelVi))==[Literal("Chủ đề đã được xác thực")]
