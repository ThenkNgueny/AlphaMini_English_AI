"""GET_VOCAB must retrieve exact source evidence when ontology mapper is cautious."""
from rdflib import Graph, URIRef, Literal, Namespace, RDF
from rdflib.namespace import XSD
from src.question_answering.query_planner import _T_LIST_VOCAB_BY_PAGE

EX=Namespace("https://alphamini.edu.vn/ontology#")


def test_vocabulary_page_query_falls_back_to_source_block_without_false_unit():
    graph=Graph()
    page=URIRef("urn:proof:page:17")
    word=URIRef("urn:proof:block:apple")
    noise=URIRef("urn:proof:page:18")
    other=URIRef("urn:proof:block:banana")
    graph.add((page,RDF.type,EX.SourcePage))
    graph.add((page,EX.pageNumber,Literal(17,datatype=XSD.integer)))
    graph.add((noise,RDF.type,EX.SourcePage))
    graph.add((noise,EX.pageNumber,Literal(18,datatype=XSD.integer)))
    for block,label,parent in ((word,"apple",page),(other,"banana",noise)):
        graph.add((block,RDF.type,EX.SourceBlock))
        graph.add((block,EX.sourceContentType,Literal("vocabulary")))
        graph.add((block,EX.partOfPage,parent))
        graph.add((block,EX.labelEn,Literal(label,lang="en")))
    results=list(graph.query(_T_LIST_VOCAB_BY_PAGE.replace("{page}","17")))
    assert len(results)==1
    assert str(results[0].vocab)=="urn:proof:block:apple"
    assert str(results[0].label)=="apple"


def test_mapped_vocabulary_block_not_returned_twice():
    graph=Graph()
    page=URIRef("urn:page:17")
    block=URIRef("urn:block:17")
    mapped=URIRef("urn:vocab:apple")
    graph.add((page,RDF.type,EX.SourcePage))
    graph.add((page,EX.pageNumber,Literal(17,datatype=XSD.integer)))
    graph.add((block,RDF.type,EX.SourceBlock))
    graph.add((block,EX.sourceContentType,Literal("vocabulary")))
    graph.add((block,EX.partOfPage,page))
    graph.add((block,EX.labelEn,Literal("apple")))
    graph.add((mapped,RDF.type,EX.VocabularyItem))
    graph.add((mapped,EX.sourceBlock,block))
    graph.add((mapped,EX.sourcePage,page))
    graph.add((mapped,EX.labelEn,Literal("apple")))
    result=list(graph.query(_T_LIST_VOCAB_BY_PAGE.replace("{page}","17")))
    assert {str(r.vocab) for r in result}=={"urn:vocab:apple"}


def test_composite_vocabulary_block_preserved_even_if_mapper_extracted_one_part():
    graph=Graph()
    page=URIRef("urn:page:10")
    block=URIRef("urn:block:10")
    mapped=URIRef("urn:vocab:hello")
    graph.add((page,RDF.type,EX.SourcePage))
    graph.add((page,EX.pageNumber,Literal(10,datatype=XSD.integer)))
    graph.add((block,RDF.type,EX.SourceBlock))
    graph.add((block,EX.sourceContentType,Literal("vocabulary")))
    graph.add((block,EX.partOfPage,page))
    graph.add((block,EX.labelEn,Literal("Hello, / Hi,")))
    graph.add((mapped,RDF.type,EX.VocabularyItem))
    graph.add((mapped,EX.sourceBlock,block))
    graph.add((mapped,EX.sourcePage,page))
    graph.add((mapped,EX.labelEn,Literal("Hello")))
    results=list(graph.query(_T_LIST_VOCAB_BY_PAGE.replace("{page}","10")))
    labels={str(r.label) for r in results}
    assert "Hello" in labels
    assert "Hello, / Hi," in labels

