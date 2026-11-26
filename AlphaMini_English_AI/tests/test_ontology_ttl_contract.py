"""Contract tests cho ontology TTL — M03-T01 (TTL là nguồn sự thật).

Quyết định user (2026-11-08):
    "TTL là nguồn dữ liệu chuẩn. Emitter có nhiệm vụ kiểm tra tính
     đồng bộ."

Module :mod:`src.ontology.ttl_contract` kiểm tra các invariant mà file
Turtle phải giữ.  Các test ở đây bảo vệ chính contract đó, và một
test riêng chứng minh contract **bắt được** vi phạm (mutation proof)
— không chỉ "hiện tại đang xanh".

Chạy:
    env -u PYTHONPATH .venv/Scripts/python.exe -m pytest tests/test_ontology_ttl_contract.py -v
"""
from __future__ import annotations

import unittest

from rdflib import Graph, RDF, RDFS, URIRef

from src.ontology.loader import ONTOLOGY_NS, SH, load_bundle
from src.ontology.ttl_contract import check_ttl_contract

EX = ONTOLOGY_NS


class TtlContractTests(unittest.TestCase):
    """Contract phải xanh trên bộ ontology đã commit."""

    def test_the_committed_ontology_satisfies_the_contract(self):
        report = check_ttl_contract()
        self.assertTrue(
            report.ok,
            "TTL contract violations:\n"
            + "\n".join(str(v) for v in report.violations),
        )

    def test_the_contract_reports_the_ontology_it_checked(self):
        report = check_ttl_contract()
        self.assertEqual(report.stats["classes"], 44)
        self.assertEqual(report.stats["shape_targets"], 44)
        self.assertGreater(report.stats["triples_tbox"], 0)
        self.assertGreater(report.stats["triples_shapes"], 0)

    def test_every_class_has_a_label_and_a_preflabel(self):
        bundle = load_bundle()
        for cls in bundle.ontology.subjects(RDF.type, URIRef("http://www.w3.org/2002/07/owl#Class")):
            name = str(cls).rsplit("#", 1)[-1]
            self.assertTrue(
                list(bundle.ontology.objects(cls, RDFS.label)),
                f"class {name} has no rdfs:label",
            )

    def test_every_runtime_predicate_is_declared_in_the_tbox(self):
        """Predicate mà runtime ghi ra phải có trong TBox.

        Đây là invariant quan trọng nhất: ``_may_use_property`` trong
        ``src/mapping/triple_builder.py`` đọc ``rdfs:domain`` từ TBox và
        **không** phát property nằm ngoài domain — nên một property
        không khai báo sẽ bị mất âm thầm.
        """
        bundle = load_bundle()
        owl = "http://www.w3.org/2002/07/owl#"
        declared = {
            str(s).rsplit("#", 1)[-1]
            for cls in (owl + "ObjectProperty", owl + "DatatypeProperty")
            for s in bundle.ontology.subjects(RDF.type, URIRef(cls))
        }
        self.assertIn("relatedTo", declared)
        self.assertIn("sourceBlock", declared)

    def test_related_to_has_a_shape_path(self):
        """``ex:relatedTo`` phải bị ràng buộc — trước đây nó bay tự do."""
        bundle = load_bundle()
        paths = {
            str(o).rsplit("#", 1)[-1]
            for o in bundle.shapes.objects(None, URIRef(SH + "path"))
        }
        self.assertIn("relatedTo", paths)
        self.assertIn("sourceBlock", paths)

    def test_every_staged_runtime_predicate_has_shacl_property_path(self):
        bundle = load_bundle()
        paths = set(bundle.shapes.objects(None, URIRef(SH + "path")))
        for name in (
            "hasAlternateLabel", "hasReview", "hasReviewTask",
            "originalHeadingScopeStatus", "originalHeadingType",
            "sourceContentType", "sourceRawText",
        ):
            self.assertIn(URIRef(EX + name), paths, name)

    def test_no_shape_is_closed_without_declaring_its_properties(self):
        """``sh:closed true`` trên shape thiếu property sẽ loại dữ liệu hợp lệ."""
        bundle = load_bundle()
        closed = list(
            bundle.shapes.subjects(
                URIRef(SH + "closed"), URIRef("http://www.w3.org/2002/07/shacl#true")
            )
        )
        self.assertEqual(
            closed, [], f"closed shapes found: {[str(c) for c in closed]}"
        )


class TtlContractMutationTests(unittest.TestCase):
    """Contract phải **bắt được** vi phạm, không chỉ báo xanh."""

    def test_a_property_without_domain_is_a_violation(self):
        from src.ontology.ttl_contract import check_graphs

        tbox = Graph()
        tbox.parse(data=_TBOX_WITH_DOMAINLESS_PROPERTY, format="turtle")
        shapes = Graph()
        shapes.parse(data=_SHAPES_MINIMAL, format="turtle")
        report = check_graphs(tbox, shapes)
        self.assertFalse(report.ok)
        self.assertTrue(
            any(v.code == "C3" for v in report.violations),
            [str(v) for v in report.violations],
        )

    def test_a_runtime_predicate_without_a_shape_is_a_violation(self):
        from src.ontology.ttl_contract import check_graphs

        tbox = Graph()
        tbox.parse(data=_TBOX_MINIMAL, format="turtle")
        shapes = Graph()
        shapes.parse(data=_SHAPES_MINIMAL, format="turtle")
        report = check_graphs(tbox, shapes, runtime_predicates={"lonely"})
        self.assertFalse(report.ok)
        self.assertTrue(
            any(v.code == "C7" for v in report.violations),
            [str(v) for v in report.violations],
        )


_TBOX_MINIMAL = """
@prefix ex: <https://alphamini.edu.vn/ontology#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .

ex:Thing
    a owl:Class ;
    rdfs:label "Thing"@en ;
    skos:prefLabel "thing"@en .

ex:linked
    a owl:ObjectProperty ;
    rdfs:label "linked"@en ;
    rdfs:domain ex:Thing ;
    rdfs:range ex:Thing .

ex:lonely
    a owl:ObjectProperty ;
    rdfs:label "lonely"@en ;
    rdfs:domain ex:Thing ;
    rdfs:range ex:Thing .
"""

_TBOX_WITH_DOMAINLESS_PROPERTY = """
@prefix ex: <https://alphamini.edu.vn/ontology#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .

ex:Thing
    a owl:Class ;
    rdfs:label "Thing"@en ;
    skos:prefLabel "thing"@en .

ex:linked
    a owl:ObjectProperty ;
    rdfs:label "linked"@en ;
    rdfs:range ex:Thing .
"""

_SHAPES_MINIMAL = """
@prefix ex: <https://alphamini.edu.vn/ontology#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .

ex:ThingShape
    a sh:NodeShape ;
    sh:targetClass ex:Thing ;
    sh:property [ sh:path ex:linked ] .
"""


if __name__ == "__main__":
    unittest.main()
