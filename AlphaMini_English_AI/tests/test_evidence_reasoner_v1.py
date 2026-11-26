"""Safety and proof integrity for isolated ontology forward rules."""
from rdflib import Graph, Namespace, RDF
from src.ontology.evidence_reasoner_v1 import ONT, PROV, derive_verified

E = Namespace("urn:test:")


def _typed_graph():
    g = Graph()
    for node, typ in ((E.unit, ONT.Unit), (E.book, ONT.Book), (E.grade, ONT.Grade),
                      (E.block, ONT.SourceBlock), (E.page, ONT.SourcePage)):
        g.add((node, RDF.type, typ))
    g.add((E.unit, ONT.partOfBook, E.book))
    g.add((E.book, ONT.partOfGrade, E.grade))
    g.add((E.block, ONT.partOfPage, E.page))
    return g


def test_three_rules_and_readonly_with_trace():
    g = _typed_graph()
    before = set(g)
    derived, proofs, issues = derive_verified(g)
    assert set(g) == before
    assert len(proofs) == len(derived) == 3 and not issues
    assert (E.unit, ONT.partOfGrade, E.grade) in derived
    assert (E.block, PROV.wasDerivedFrom, E.page) in derived
    assert (E.unit, PROV.wasDerivedFrom, E.book) in derived
    assert all(all(p in g for p in proof.premises) for proof in proofs)
    assert set(derive_verified(g)[0]) == set(derived)


def test_conflicting_grade_denies_new_grade_claim():
    g = _typed_graph()
    g.add((E.unit, ONT.partOfGrade, E.other_grade))
    derived, proofs, issues = derive_verified(g)
    assert (E.unit, ONT.partOfGrade, E.grade) not in derived
    assert any(i["reason"] == "CONFLICTING_UNIT_GRADE" for i in issues)


def test_ambiguous_book_denies_rule():
    g = _typed_graph()
    g.add((E.unit, ONT.partOfBook, E.book2))
    derived, _, issues = derive_verified(g)
    assert (E.unit, ONT.partOfGrade, E.grade) not in derived
    assert any(i["reason"] == "AMBIGUOUS_BOOK" for i in issues)


def test_missing_types_and_unverified_block_do_not_infer():
    g = _typed_graph()
    g.remove((E.page, RDF.type, ONT.SourcePage))
    g.remove((E.grade, RDF.type, ONT.Grade))
    derived, _, issues = derive_verified(g)
    assert (E.block, PROV.wasDerivedFrom, E.page) not in derived
    assert (E.unit, ONT.partOfGrade, E.grade) not in derived
    assert any(i["reason"] == "UNTYPED_GRADE" for i in issues)


def test_no_inverse_assertions_from_ambiguous_ontology_domains():
    g = _typed_graph()
    derived, _, _ = derive_verified(g)
    assert not list(derived.triples((None, ONT.hasUnit, None)))
    assert not list(derived.triples((None, ONT.hasBook, None)))
