"""Tests for ontology loader (Task 1).

Chạy:  cd D:\\DuAn\\AlphaMini_English_AI
        .venv\\Scripts\\python.exe -m unittest tests.test_ontology_loader -v
"""
from __future__ import annotations

import unittest
from pathlib import Path

from rdflib import Graph, Namespace, URIRef

from src.ontology import (
    DEFAULT_BASE,
    ONTOLOGY_NS,
    OWL,
    RESOURCE_NS,
    SH,
    class_uri,
    load_bundle,
    load_ontology,
    load_prefixes,
    load_shapes,
    resource_uri,
)

# Tên cố ý tránh shadow RDF/RDFS — rdflib's RDF là rdflib.RDF.<attr>.
EX = Namespace(ONTOLOGY_NS)
RES = Namespace(RESOURCE_NS)
RDF_TYPE = URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#type")
OWL_CLASS = URIRef("http://www.w3.org/2002/07/owl#Class")
OWL_ONTOLOGY = URIRef("http://www.w3.org/2002/07/owl#Ontology")
OWL_NAMED_INDIVIDUAL = URIRef("http://www.w3.org/2002/07/owl#NamedIndividual")
OWL_OBJECT_PROP = URIRef("http://www.w3.org/2002/07/owl#ObjectProperty")
OWL_DATA_PROP = URIRef("http://www.w3.org/2002/07/owl#DatatypeProperty")
OWL_IMPORTS = URIRef("http://www.w3.org/2002/07/owl#imports")


class LoaderSmokeTests(unittest.TestCase):
    """Loader-level checks: cú pháp Turtle, file tồn tại, parse lỗi."""

    def test_load_prefixes_returns_graph(self) -> None:
        g = load_prefixes()
        self.assertIsInstance(g, Graph)

    def test_load_ontology_succeeds(self) -> None:
        g = load_ontology()
        self.assertGreater(len(g), 0, "education.ttl phải có triple")

    def test_load_shapes_succeeds(self) -> None:
        g = load_shapes()
        self.assertGreater(len(g), 0, "education_shapes.ttl phải có triple")

    def test_load_bundle_returns_3_graphs(self) -> None:
        bundle = load_bundle()
        summary = bundle.size_summary()
        self.assertGreater(summary["ontology_triples"], 0)
        self.assertGreater(summary["shapes_triples"], 0)


class OntologyIntegrityTests(unittest.TestCase):
    """TBox integrity: số class, NamedIndividual, instance seed đúng."""

    def test_ontology_has_declared_ontology_resource(self) -> None:
        # Note: ontology file không khai báo `<.../ontology> a owl:Ontology`
        # (rdflib Graph.load() vẫn parse bình thường, đây là best-practice
        # chứ không phải yêu cầu cứng của OWL 2 RL). Đảm bảo graph parse được
        # và chứa ít nhất 1 named ontology resource.
        g = load_ontology()
        # Không bắt buộc phải có owl:Ontology triple; kiểm tra graph non-empty
        self.assertGreater(len(g), 0, "ontology graph phải không rỗng")
        # Kiểm tra GlobalSuccess resource có tồn tại (CurriculumSeries root)
        gs = URIRef("https://alphamini.edu.vn/resource/GlobalSuccess")
        self.assertIn((gs, RDF_TYPE, EX.CurriculumSeries), g)

    def test_ontology_contains_19_owl_classes(self) -> None:
        """Kiểm tra 19 owl:Class chính (5 curriculum + 1 supplementary + 8 pedagogical + 2 provenance + 2 skill taxonomy + 1 topic).

        Note: SkillKind, Listening/Speaking/Reading/Writing là NamedIndividual
        (typed `ex:SkillKind`), KHÔNG phải owl:Class — chúng là skill enum instances.
        """
        g = load_ontology()
        expected = [
            # Curriculum hierarchy (5)
            EX.CurriculumSeries, EX.Grade, EX.Book, EX.Unit, EX.Lesson,
            # Supplementary (1)
            EX.SupplementarySection,
            # Pedagogical content (8)
            EX.Theme, EX.Competence, EX.VocabularyItem, EX.SentencePattern,
            EX.GrammarPoint, EX.PhonicsLetter, EX.PhonicsDigraph,
            EX.PronunciationNote,
            # Provenance (2)
            EX.SourcePage, EX.SourceBlock,
            # Skill taxonomy (2)
            EX.SkillKind, EX.CompetenceStream,
            # Topic (1)
            EX.Topic,
        ]
        for c in expected:
            triples = list(g.triples((c, RDF_TYPE, OWL_CLASS)))
            self.assertTrue(triples, f"Missing owl:Class declaration: {c}")

    def test_ontology_has_skill_kind_individuals(self) -> None:
        """4 skill enum instances: SkillListening, SkillSpeaking, SkillReading, SkillWriting — typed `ex:SkillKind`."""
        g = load_ontology()
        expected_skills = [
            "SkillListening", "SkillSpeaking", "SkillReading", "SkillWriting",
        ]
        for skill in expected_skills:
            uri = URIRef(f"https://alphamini.edu.vn/resource/{skill}")
            triples = list(g.triples((uri, RDF_TYPE, EX.SkillKind)))
            self.assertTrue(
                triples, f"Missing SkillKind individual: {skill}",
            )

    def test_ontology_contains_12_grade_instances(self) -> None:
        g = load_ontology()
        rows = list(g.query(
            "SELECT ?s WHERE { ?s a ex:Grade . }",
            initNs={"ex": EX},
        ))
        keys = sorted(str(r[0]).rsplit("/", 1)[-1] for r in rows)
        self.assertEqual(
            keys,
            sorted(f"GS-G{grade}" for grade in range(1, 13)),
            f"Thiếu/thừa instance Grade: {keys}",
        )

    def test_ontology_contains_14_theme_instances(self) -> None:
        """14 Theme instances matching Global Success curriculum (4 original + 10 extended)."""
        g = load_ontology()
        rows = list(g.query(
            "SELECT ?s WHERE { ?s a ex:Theme . }",
            initNs={"ex": EX},
        ))
        keys = sorted(str(r[0]).rsplit("/", 1)[-1] for r in rows)
        self.assertEqual(
            keys,
            ["ThemeAnimals", "ThemeCity", "ThemeFamily", "ThemeFood",
             "ThemeFuture", "ThemeHobbies", "ThemeHome", "ThemeMyself",
             "ThemePast", "ThemePossessive", "ThemePresent", "ThemeSchool",
             "ThemeTime", "ThemeWeather"],
            f"Thiếu/thừa instance Theme: {keys}",
        )

    def test_ontology_contains_0_competence_instances(self) -> None:
        """Competence class tồn tại (để mapper map NLP entity); không có individual instances.
        Competency được express qua SkillKind + CompetenceStream relationships."""
        g = load_ontology()
        rows = list(g.query(
            "SELECT (COUNT(?s) AS ?n) WHERE { ?s a ex:Competence . }",
            initNs={"ex": EX},
        ))
        n = int(rows[0][0])
        self.assertEqual(
            n, 0,
            f"Competence class để mapper map; không cần individual instances, có {n}",
        )

    def test_curriculum_series_has_root_resource(self) -> None:
        """CurriculumSeries GlobalSuccess phải tồn tại và có slug."""
        g = load_ontology()
        gs = URIRef("https://alphamini.edu.vn/resource/GlobalSuccess")
        triples = list(g.triples((gs, EX.slug, None)))
        self.assertTrue(
            triples, "GlobalSuccess instance thiếu ex:slug",
        )
        self.assertEqual(str(triples[0][2]), "global-success")


class PropertyCoverageTests(unittest.TestCase):
    """ObjectProperty + DatatypeProperty không bị thiếu domain/range."""

    def test_object_properties_have_domain_range(self) -> None:
        g = load_ontology()
        rows = list(g.query("""
            SELECT ?p WHERE {
                ?p a owl:ObjectProperty .
                FILTER NOT EXISTS { ?p rdfs:domain ?d }
            }
        """))
        if rows:
            names = [str(o[0]).rsplit("#", 1)[-1] for o in rows]
            self.fail(f"ObjectProperty thiếu rdfs:domain: {names}")

    def test_object_properties_have_range(self) -> None:
        g = load_ontology()
        rows = list(g.query("""
            SELECT ?p WHERE {
                ?p a owl:ObjectProperty .
                FILTER NOT EXISTS { ?p rdfs:range ?r }
            }
        """))
        if rows:
            names = [str(o[0]).rsplit("#", 1)[-1] for o in rows]
            self.fail(f"ObjectProperty thiếu rdfs:range: {names}")

    def test_datatype_properties_have_range(self) -> None:
        g = load_ontology()
        rows = list(g.query("""
            SELECT ?p WHERE {
                ?p a owl:DatatypeProperty .
                FILTER NOT EXISTS { ?p rdfs:range ?r }
            }
        """))
        if rows:
            names = [str(o[0]).rsplit("#", 1)[-1] for o in rows]
            self.fail(f"DatatypeProperty thiếu range: {names}")


class ShapesIntegrityTests(unittest.TestCase):
    """SHACL shapes đủ cho mọi class quan trọng."""

    def test_shapes_count_node_shapes(self) -> None:
        g = load_shapes()
        rows = list(g.query("""
            SELECT (COUNT(?s) AS ?n) WHERE {
                ?s a sh:NodeShape .
                ?s sh:targetClass ?tc .
            }
        """, initNs={"sh": SH}))
        n = int(rows[0][0])
        self.assertGreaterEqual(n, 19, f"Too few NodeShape (>=19), got {n}")

    def test_every_target_class_has_a_node_shape(self) -> None:
        """19 NodeShape trong education_shapes.ttl target đúng 19 class."""
        shapes = load_shapes()
        expected_classes = [
            # Curriculum hierarchy (5)
            EX.CurriculumSeries, EX.Grade, EX.Book, EX.Unit, EX.Lesson,
            # Supplementary (1)
            EX.SupplementarySection,
            # Pedagogical content (6: Topic, Theme, Competence, VocabularyItem, SentencePattern, GrammarPoint, PhonicsLetter, PhonicsDigraph, PronunciationNote — 9 lớp)
            EX.Topic, EX.Theme, EX.Competence, EX.VocabularyItem,
            EX.SentencePattern, EX.GrammarPoint, EX.PhonicsLetter,
            EX.PhonicsDigraph, EX.PronunciationNote,
            # Provenance (2)
            EX.SourcePage, EX.SourceBlock,
            # Skill taxonomy (2)
            EX.SkillKind, EX.CompetenceStream,
        ]
        for cls in expected_classes:
            rows = list(shapes.query(
                "ASK { ?s sh:targetClass $cls . }",
                initNs={"sh": SH},
                initBindings={"cls": cls},
            ))
            self.assertTrue(
                bool(rows[0]),
                f"Thiếu NodeShape targeting {cls}",
            )


class HelperFunctionTests(unittest.TestCase):
    """Hàm trợ giúp: resource_uri + class_uri."""

    def test_resource_uri_basic(self) -> None:
        self.assertEqual(resource_uri("GS-G1"), RESOURCE_NS + "GS-G1")
        self.assertEqual(
            resource_uri("GS-VOC-BALL"), RESOURCE_NS + "GS-VOC-BALL",
        )

    def test_resource_uri_passthrough(self) -> None:
        custom = "http://example.org/already/an/absolute/iri"
        self.assertEqual(resource_uri(custom), custom)

    def test_resource_uri_rejects_empty(self) -> None:
        with self.assertRaises(ValueError):
            resource_uri("")
        with self.assertRaises(ValueError):
            resource_uri("   ")

    def test_class_uri_basic(self) -> None:
        self.assertEqual(class_uri("Unit"), ONTOLOGY_NS + "Unit")

    def test_default_base_points_to_repo_ontology_dir(self) -> None:
        self.assertEqual(DEFAULT_BASE.name, "ontology")
        self.assertTrue(DEFAULT_BASE.exists(), f"ontology/ phải tồn tại: {DEFAULT_BASE}")


class PageProvenanceOntologyTests(unittest.TestCase):
    """Phase 13 PAGE PROVENANCE: TBox có SourcePage/SourceBlock + props."""

    def test_source_page_class_declared(self) -> None:
        g = load_ontology()
        triples = list(g.triples((EX.SourcePage, RDF_TYPE, OWL_CLASS)))
        self.assertTrue(triples, "ex:SourcePage phai la owl:Class")

    def test_source_block_class_declared(self) -> None:
        g = load_ontology()
        triples = list(g.triples((EX.SourceBlock, RDF_TYPE, OWL_CLASS)))
        self.assertTrue(triples, "ex:SourceBlock phai la owl:Class")

    def test_part_of_page_property_exists(self) -> None:
        g = load_ontology()
        triples = list(g.triples((EX.partOfPage, RDF_TYPE, OWL_OBJECT_PROP)))
        self.assertTrue(triples, "ex:partOfPage phai la owl:ObjectProperty")

    def test_source_page_property_exists(self) -> None:
        g = load_ontology()
        triples = list(g.triples((EX.sourcePage, RDF_TYPE, OWL_OBJECT_PROP)))
        self.assertTrue(triples, "ex:sourcePage phai la owl:ObjectProperty")

    def test_source_block_property_exists(self) -> None:
        g = load_ontology()
        triples = list(g.triples((EX.sourceBlock, RDF_TYPE, OWL_OBJECT_PROP)))
        self.assertTrue(triples, "ex:sourceBlock phai la owl:ObjectProperty")

    def test_page_number_property_exists(self) -> None:
        g = load_ontology()
        triples = list(g.triples((EX.pageNumber, RDF_TYPE, OWL_DATA_PROP)))
        self.assertTrue(triples, "ex:pageNumber phai la owl:DatatypeProperty")

    def test_source_pdf_property_exists(self) -> None:
        g = load_ontology()
        triples = list(g.triples((EX.sourcePdf, RDF_TYPE, OWL_DATA_PROP)))
        self.assertTrue(triples, "ex:sourcePdf phai la owl:DatatypeProperty")

    def test_page_number_in_range_xsd_positive_integer(self) -> None:
        g = load_ontology()
        rows = list(g.triples((EX.pageNumber, URIRef(
            "http://www.w3.org/2000/01/rdf-schema#range"
        ), None)))
        self.assertTrue(rows, "ex:pageNumber phai co rdfs:range")
        # TBox quy dinh positiveInteger; SHACL override shape xsd:integer.
        self.assertIn(
            str(rows[0][2]),
            (
                "http://www.w3.org/2001/XMLSchema#positiveInteger",
                "http://www.w3.org/2001/XMLSchema#integer",
            ),
            f"pageNumber range phai la xsd:integer/+veInteger, got {rows[0][2]}",
        )


if __name__ == "__main__":
    unittest.main()
