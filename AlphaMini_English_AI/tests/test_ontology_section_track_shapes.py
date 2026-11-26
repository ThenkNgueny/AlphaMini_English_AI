"""SHACL coverage for ``ex:Section`` and ``ex:Track``.

Why this file exists
--------------------
``src/structure/class_router.py`` maps a heading classified as ``section``
or ``track`` to ``ex:Section`` / ``ex:Track``.  Neither class was
declared in ``ontology/education.ttl`` and neither had a NodeShape, so
all 13 instances of the real Dataset (1 Section + 12 Track) escaped
every SHACL constraint: the report said ``conforms=True`` while those
instances were never checked at all.

These tests lock the contract in place:

* the two classes are declared in the TBox;
* both have a NodeShape;
* the shape really bites — a Track without ``ex:partOfUnit`` /
  ``ex:belongsTo`` / ``ex:sourcePage`` is reported as a violation
  (this is the *negative* test: without it, a shape that silently
  matches nothing would look identical to a working shape);
* the real Dataset still conforms with the new shapes in place.
"""
from __future__ import annotations

import unittest
from pathlib import Path

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import RDF

from src.ontology.loader import load_ontology, load_shapes

EX = Namespace("https://alphamini.edu.vn/ontology#")
RES = Namespace("https://alphamini.edu.vn/resource/")
SH = Namespace("http://www.w3.org/ns/shacl#")

REAL_DATASET = Path("data/datasets/ds-0d20233d637d6d93")


class TestDeclaration(unittest.TestCase):
    """The two classes must exist in the TBox and have a NodeShape."""

    def test_section_and_track_are_declared_classes(self) -> None:
        onto = load_ontology()
        for cls in (EX.Section, EX.Track):
            with self.subTest(cls=cls):
                self.assertIn(
                    (cls, RDF.type, URIRef("http://www.w3.org/2002/07/owl#Class")),
                    onto,
                    f"{cls} phải được khai báo là owl:Class trong education.ttl",
                )

    def test_section_and_track_have_a_node_shape(self) -> None:
        shapes = load_shapes()
        for cls in (EX.Section, EX.Track):
            with self.subTest(cls=cls):
                rows = list(
                    shapes.query(
                        "ASK { ?s sh:targetClass $cls . }",
                        initNs={"sh": SH},
                        initBindings={"cls": cls},
                    )
                )
                self.assertTrue(
                    bool(rows[0]),
                    f"{cls} phải có NodeShape trong education_shapes.ttl",
                )

    def test_the_shape_requires_the_hierarchy_links(self) -> None:
        """The shape must demand the links that carry the hierarchy."""
        shapes = load_shapes()
        for cls in (EX.Section, EX.Track):
            for prop in (EX.partOfUnit, EX.belongsTo, EX.sourcePage):
                with self.subTest(cls=cls, prop=prop):
                    rows = list(
                        shapes.query(
                            """
                            ASK {
                                ?shape sh:targetClass $cls ;
                                       sh:property ?pshape .
                                ?pshape sh:path $prop ;
                                        sh:minCount 1 .
                            }
                            """,
                            initNs={"sh": SH},
                            initBindings={"cls": cls, "prop": prop},
                        )
                    )
                    self.assertTrue(
                        bool(rows[0]),
                        f"{cls} shape phải yêu cầu {prop} (minCount 1)",
                    )


class TestNoUndeclaredRouterClass(unittest.TestCase):
    """Guard against the gap repeating itself.

    ``src/structure/class_router.py`` decides which ontology class a
    heading becomes.  Every class it can emit must be declared in the
    TBox *and* covered by a NodeShape — otherwise the instances it
    creates escape validation silently, exactly like ``ex:Section`` and
    ``ex:Track`` did.
    """

    def test_every_router_class_is_declared_and_shaped(self) -> None:
        from src.structure.class_router import CLASS_FOR_HEADING

        onto = load_ontology()
        shapes = load_shapes()
        owl_class = URIRef("http://www.w3.org/2002/07/owl#Class")
        missing: list[str] = []
        for class_uri in sorted(set(CLASS_FOR_HEADING.values())):
            uri = URIRef(class_uri)
            if (uri, RDF.type, owl_class) not in onto:
                missing.append(f"{uri} chưa khai báo trong TBox")
                continue
            rows = list(
                shapes.query(
                    "ASK { ?s sh:targetClass $cls . }",
                    initNs={"sh": SH},
                    initBindings={"cls": uri},
                )
            )
            if not bool(rows[0]):
                missing.append(f"{uri} chưa có NodeShape")
        self.assertEqual(
            [],
            missing,
            "Mọi class do class_router sinh ra phải được khai báo + có shape: "
            f"{missing}",
        )

    def test_the_predicates_emitted_by_the_triple_builder_are_declared(self) -> None:
        """``ex:belongsTo`` / ``ex:relatedTo`` / ``ex:hasAlternateLabel``.

        These three predicates were emitted into the published graph
        while the TBox did not declare them at all, so the ontology could
        not explain its own data.
        """
        onto = load_ontology()
        owl_obj = URIRef("http://www.w3.org/2002/07/owl#ObjectProperty")
        owl_data = URIRef("http://www.w3.org/2002/07/owl#DatatypeProperty")
        for prop, kind in (
            (EX.belongsTo, owl_obj),
            (EX.relatedTo, owl_obj),
            (EX.hasAlternateLabel, owl_data),
        ):
            with self.subTest(prop=prop):
                self.assertIn(
                    (prop, RDF.type, kind),
                    onto,
                    f"{prop} phải được khai báo trong education.ttl",
                )


class TestShapeBites(unittest.TestCase):
    """Negative test: the new shapes must actually reject broken data."""

    def _validate(self, graph: Graph):
        from pyshacl import validate

        return validate(
            graph,
            shacl_graph=load_shapes(),
            ont_graph=load_ontology(),
            inference="none",
            meta_shacl=False,
            debug=False,
            serialize_report_graph=False,
        )

    def _minimal_graph(self) -> Graph:
        """A graph where a Track satisfies every constraint of TrackShape."""
        g = Graph()
        track = RES["GS-TRACK-TEST"]
        unit = RES["GS-UNIT-1"]
        lesson = RES["GS-LESSON-1"]
        page = URIRef("urn:alphamini:source:test:page:0001")

        g.add((track, RDF.type, EX.Track))
        g.add((track, EX.slug, Literal("abcdef123456")))
        g.add((track, EX.labelEn, Literal("Track")))
        g.add((track, EX.partOfUnit, unit))
        g.add((track, EX.belongsTo, lesson))
        g.add((track, EX.sourcePage, page))

        # The linked nodes must be typed inside the validated graph, because
        # the shape says ``sh:class ex:Unit`` / ``sh:class ex:Lesson`` /
        # ``sh:class ex:SourcePage``.
        g.add((unit, RDF.type, EX.Unit))
        g.add((unit, EX.slug, Literal("abcdef123457")))
        g.add((unit, EX.labelEn, Literal("Unit 1")))
        g.add((unit, EX.labelVi, Literal("Đơn vị 1")))
        g.add((unit, EX.unitNumber, Literal(1)))
        g.add((unit, EX.orderInBook, Literal(1)))
        # ``UnitShape`` also demands a Grade — the fixture provides one so
        # the only possible violations are the ones the test provokes.
        grade = RES["GS-G1"]
        g.add((grade, RDF.type, EX.Grade))
        g.add((grade, EX.slug, Literal("abcdef123459")))
        g.add((grade, EX.labelEn, Literal("Grade 1")))
        g.add((grade, EX.labelVi, Literal("Lớp 1")))
        g.add((grade, EX.gradeNumber, Literal(1)))
        g.add((unit, EX.partOfGrade, grade))
        series = RES["GlobalSuccess"]
        g.add((series, RDF.type, EX.CurriculumSeries))
        g.add((series, EX.slug, Literal("global-success")))
        g.add((series, EX.labelEn, Literal("Global Success")))
        g.add((series, EX.labelVi, Literal("Global Success")))
        g.add((grade, EX.partOfCurriculum, series))

        g.add((lesson, RDF.type, EX.Lesson))
        g.add((lesson, EX.slug, Literal("abcdef123458")))
        g.add((lesson, EX.labelEn, Literal("Lesson 1")))
        g.add((lesson, EX.orderInUnit, Literal(1)))
        g.add((lesson, EX.partOfUnit, unit))

        g.add((page, RDF.type, EX.SourcePage))
        g.add((page, EX.slug, Literal("page-0001")))
        g.add((page, EX.labelEn, Literal("Page 1")))
        g.add((page, EX.pageNumber, Literal(1)))
        return g

    def test_a_complete_track_conforms(self) -> None:
        conforms, _g, text = self._validate(self._minimal_graph())
        self.assertTrue(conforms, f"graph hợp lệ phải conform:\n{text[:2000]}")

    def test_a_track_without_part_of_unit_is_rejected(self) -> None:
        g = self._minimal_graph()
        track = RES["GS-TRACK-TEST"]
        g.remove((track, EX.partOfUnit, None))
        conforms, _g, text = self._validate(g)
        self.assertFalse(
            conforms,
            "Track thiếu ex:partOfUnit phải bị SHACL báo vi phạm "
            f"(đang conform):\n{text[:2000]}",
        )
        self.assertIn("partOfUnit", text)

    def test_a_track_without_source_page_is_rejected(self) -> None:
        g = self._minimal_graph()
        track = RES["GS-TRACK-TEST"]
        g.remove((track, EX.sourcePage, None))
        conforms, _g, text = self._validate(g)
        self.assertFalse(
            conforms,
            "Track thiếu ex:sourcePage phải bị SHACL báo vi phạm "
            f"(đang conform):\n{text[:2000]}",
        )
        self.assertIn("sourcePage", text)

    def test_a_track_without_belongs_to_is_rejected(self) -> None:
        g = self._minimal_graph()
        track = RES["GS-TRACK-TEST"]
        g.remove((track, EX.belongsTo, None))
        conforms, _g, text = self._validate(g)
        self.assertFalse(
            conforms,
            "Track thiếu ex:belongsTo phải bị SHACL báo vi phạm "
            f"(đang conform):\n{text[:2000]}",
        )
        self.assertIn("belongsTo", text)


@unittest.skipUnless(
    (Path("data/datasets/ds-0d20233d637d6d93/dataset.json")).is_file(),
    "real Dataset không có trong workspace",
)
class TestRealDatasetStillConforms(unittest.TestCase):
    """The real Dataset must still conform with the new shapes."""

    def test_real_dataset_graph_conforms(self) -> None:
        from src.kb.dataset_loader import load_dataset
        from src.kb.pipeline import run_pipeline

        data, blocks, _ = load_dataset(REAL_DATASET)
        res = run_pipeline(
            blocks,
            fuseki=None,
            graph_uri=None,
            dry_run=True,
            run_shacl=True,
            pdf_filename=data.get("source_filename"),
        )
        report = res["shacl_report"]
        self.assertTrue(
            report.get("conforms"),
            "Dataset thật phải conform sau khi thêm shape Section/Track:\n"
            f"{(report.get('report_text') or '')[:2500]}",
        )
        self.assertEqual(0, report.get("violation_count"))

    def test_real_dataset_contains_both_classes(self) -> None:
        """The dataset must actually exercise the new shapes."""
        from src.kb.dataset_loader import load_dataset
        from src.kb.pipeline import run_pipeline

        data, blocks, _ = load_dataset(REAL_DATASET)
        res = run_pipeline(
            blocks,
            fuseki=None,
            graph_uri=None,
            dry_run=True,
            run_shacl=False,
            pdf_filename=data.get("source_filename"),
        )
        graph = res["graph"]
        for cls in (EX.Section, EX.Track):
            with self.subTest(cls=cls):
                n = len(list(graph.triples((None, RDF.type, cls))))
                self.assertGreater(
                    n, 0, f"{cls} không có instance nào trong Dataset thật"
                )


if __name__ == "__main__":
    unittest.main()
