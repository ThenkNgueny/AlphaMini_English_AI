"""Jena normalizes RDF 1.1 xsd:string; preserve all other strict differences."""
from rdflib import Graph,Literal,URIRef
from rdflib.namespace import XSD
from rdflib.compare import isomorphic
from scripts.sync_v3_isolated import _rdf11_equivalent_form


def test_jena_explicit_string_vs_plain_string_is_semantically_identical():
    s=URIRef("urn:test:s")
    p=URIRef("urn:test:p")
    a=Graph()
    b=Graph()
    a.add((s,p,Literal("hello",datatype=XSD.string)))
    b.add((s,p,Literal("hello")))
    assert isomorphic(_rdf11_equivalent_form(a),_rdf11_equivalent_form(b))


def test_numeric_typed_literal_is_not_plain_string():
    s=URIRef("urn:test:s")
    p=URIRef("urn:test:p")
    a=Graph()
    b=Graph()
    a.add((s,p,Literal("42",datatype=XSD.integer)))
    b.add((s,p,Literal("42")))
    assert not isomorphic(_rdf11_equivalent_form(a),_rdf11_equivalent_form(b))


def test_different_language_tag_is_not_ignored():
    s=URIRef("urn:test:s")
    p=URIRef("urn:test:p")
    a=Graph()
    b=Graph()
    a.add((s,p,Literal("trang",lang="vi")))
    b.add((s,p,Literal("trang",lang="en")))
    assert not isomorphic(_rdf11_equivalent_form(a),_rdf11_equivalent_form(b))


def test_different_text_is_not_hidden_by_matching_count():
    s=URIRef("urn:test:s")
    p=URIRef("urn:test:p")
    a=Graph()
    b=Graph()
    a.add((s,p,Literal("Lesson 1",datatype=XSD.string)))
    b.add((s,p,Literal("Lesson 2")))
    assert not isomorphic(_rdf11_equivalent_form(a),_rdf11_equivalent_form(b))
