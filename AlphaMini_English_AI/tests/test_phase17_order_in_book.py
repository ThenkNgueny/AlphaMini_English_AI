"""PHASE 17 — ``ex:orderInBook`` must match the catalogue of the series.

The defect
----------
``ex:orderInBook`` states **where a Unit sits inside its Book** (the
ontology: *"Thứ tự Unit trong Book (1-based)"*).  The mapping layer
derived it from the position of the Unit among the siblings it could
*see*, i.e. among the headings of the ingested page range.

A Dataset that covers only part of a volume therefore published
``orderInBook = 1, 2`` — the position inside the *subset* — while the
catalogue of the series publishes ``5, 10`` — the position inside the
*Book*.  A consumer that joins the dataset graph with the catalogue
graph on ``ex:orderInBook`` silently got the wrong rows.

The fix
-------
The catalogue of the series is the authority: it holds one ``ex:Unit``
per Unit of every volume, with ``ex:partOfBook`` + ``ex:unitNumber`` +
``ex:orderInBook``.  The builder now joins on
``(ex:partOfBook, ex:unitNumber)`` — the catalogue and the Dataset
describe the same Unit with different IRIs, so the IRI cannot be the
key.

The tests below use synthetic units and a fake catalogue; no Unit
number, book URI or Dataset id of the real books is hard-coded.
"""
from __future__ import annotations

import unittest

from rdflib import Literal, URIRef

from src.kb.book_identity import BookIdentity
from src.kb.catalogue_order import (
    CATALOGUE_GRAPH,
    fetch_unit_order_in_book,
)
from src.mapping.triple_builder import build_triples
from src.ontology.loader import ONTOLOGY_NS, RESOURCE_NS
from src.structure.class_router import ClassNode
from src.structure.heading_detector import HeadingEvent


def _unit_node(unit_number: int, *, page: int = 10, reading_order: int = 1):
    """A Unit class node as the router produces it."""
    h = HeadingEvent(
        page_number=page,
        block_id=f"p{page:04d}-r{reading_order:03d}",
        reading_order=reading_order,
        classification="unit",
        canonical_key=f"unit-{unit_number}",
        canonical_label_en=f"Unit {unit_number}",
        canonical_label_vi=None,
        stable_key=f"GS-UNIT-{unit_number}",
        raw_text=f"Unit {unit_number}",
        cleaned_text=f"Unit {unit_number}",
        confidence=0.95,
    )
    return ClassNode(
        heading=h,
        class_uri=f"{ONTOLOGY_NS}Unit",
        instance_uri=f"{RESOURCE_NS}GS-UNIT-{unit_number}",
        parent_uri=None,
        depth=0,
    )


def _book_identity(tap: int = 1) -> BookIdentity:
    return BookIdentity(
        grade_number=3,
        tap_number=tap,
        series_slug="GlobalSuccess",
        pdf_label=f"TiengAnh3GS-T{tap}",
    )


class FakeCatalogue:
    """Answers the catalogue query with a fixed Unit ordering."""

    def __init__(self, order: dict[tuple[str, int], int]):
        self.order = order
        self.queries: list[str] = []

    def query(self, sparql: str) -> dict:
        self.queries.append(sparql)
        bindings = []
        for (book, num), ordv in self.order.items():
            bindings.append({
                "book": {"type": "uri", "value": book},
                "num": {"type": "literal", "value": str(num)},
                "ord": {"type": "literal", "value": str(ordv)},
            })
        return {"results": {"bindings": bindings}}


class BrokenCatalogue:
    """A catalogue that cannot be read at all."""

    def query(self, sparql: str) -> dict:
        raise RuntimeError("catalogue offline")


class CatalogueQueryTest(unittest.TestCase):
    """The catalogue read must be a real SPARQL query against the right graph."""

    def test_the_query_targets_the_catalogue_graph(self) -> None:
        fake = FakeCatalogue({})
        fetch_unit_order_in_book(fake)
        self.assertEqual(len(fake.queries), 1)
        self.assertIn(CATALOGUE_GRAPH, fake.queries[0])
        self.assertIn("orderInBook", fake.queries[0])
        self.assertIn("unitNumber", fake.queries[0])
        self.assertIn("partOfBook", fake.queries[0])

    def test_the_readings_are_keyed_by_book_and_unit_number(self) -> None:
        book = "https://alphamini.edu.vn/resource/GS-G3-B1"
        fake = FakeCatalogue({(book, 5): 5, (book, 10): 10})
        order = fetch_unit_order_in_book(fake)
        self.assertEqual(order[(book, 5)], 5)
        self.assertEqual(order[(book, 10)], 10)

    def test_an_unreadable_catalogue_yields_no_order(self) -> None:
        """A broken catalogue must not break the publication."""
        self.assertEqual(fetch_unit_order_in_book(BrokenCatalogue()), {})


class OrderInBookComesFromTheCatalogueTest(unittest.TestCase):
    """The published number must be the position inside the *Book*."""

    def test_the_catalogue_number_wins_over_the_local_position(self) -> None:
        identity = _book_identity()
        book_uri = identity.book_uri
        self.assertTrue(book_uri)
        catalogue = {(book_uri, 5): 5, (book_uri, 10): 10}

        nodes = [
            _unit_node(5, page=10, reading_order=1),
            _unit_node(10, page=20, reading_order=1),
        ]
        g = build_triples(
            nodes,
            [],
            book_identity=identity,
            catalogue_order=catalogue,
        )

        order = {
            str(s): int(o)
            for s, o in g.subject_objects(URIRef(ONTOLOGY_NS + "orderInBook"))
        }
        self.assertEqual(
            order.get(f"{RESOURCE_NS}GS-UNIT-5"),
            5,
            "the catalogue says Unit 5 is the 5th Unit of its Book",
        )
        self.assertEqual(
            order.get(f"{RESOURCE_NS}GS-UNIT-10"),
            10,
            "the catalogue says Unit 10 is the 10th Unit of its Book",
        )

    def test_the_local_position_is_the_fallback(self) -> None:
        """Without a catalogue the builder keeps the position it can see."""
        identity = _book_identity()
        nodes = [
            _unit_node(5, page=10, reading_order=1),
            _unit_node(10, page=20, reading_order=1),
        ]
        g = build_triples(nodes, [], book_identity=identity)
        order = {
            str(s): int(o)
            for s, o in g.subject_objects(URIRef(ONTOLOGY_NS + "orderInBook"))
        }
        self.assertEqual(order.get(f"{RESOURCE_NS}GS-UNIT-5"), 1)
        self.assertEqual(order.get(f"{RESOURCE_NS}GS-UNIT-10"), 2)

    def test_a_catalogue_without_the_book_falls_back_to_the_local_position(
        self,
    ) -> None:
        """A book that is not catalogued yet keeps the local numbering."""
        identity = _book_identity()
        catalogue = {("https://example.org/other-book", 5): 5}
        nodes = [_unit_node(5, page=10, reading_order=1)]
        g = build_triples(
            nodes, [], book_identity=identity, catalogue_order=catalogue
        )
        order = {
            str(s): int(o)
            for s, o in g.subject_objects(URIRef(ONTOLOGY_NS + "orderInBook"))
        }
        self.assertEqual(order.get(f"{RESOURCE_NS}GS-UNIT-5"), 1)

    def test_the_number_is_emitted_once_per_unit(self) -> None:
        """``ex:orderInBook`` is ``sh:maxCount 1``."""
        identity = _book_identity()
        nodes = [_unit_node(5, page=10, reading_order=1)]
        g = build_triples(
            nodes,
            [],
            book_identity=identity,
            catalogue_order={(identity.book_uri, 5): 5},
        )
        unit = URIRef(f"{RESOURCE_NS}GS-UNIT-5")
        values = list(g.objects(unit, URIRef(ONTOLOGY_NS + "orderInBook")))
        self.assertEqual(len(values), 1)
        self.assertEqual(values[0], Literal(5))

    def test_the_unit_number_is_still_published(self) -> None:
        """The catalogue numbering must not replace ``ex:unitNumber``."""
        identity = _book_identity()
        nodes = [_unit_node(5, page=10, reading_order=1)]
        g = build_triples(
            nodes,
            [],
            book_identity=identity,
            catalogue_order={(identity.book_uri, 5): 5},
        )
        unit = URIRef(f"{RESOURCE_NS}GS-UNIT-5")
        self.assertEqual(
            list(g.objects(unit, URIRef(ONTOLOGY_NS + "unitNumber"))),
            [Literal(5)],
        )


class LessonOrderIsNotTakenFromTheCatalogueTest(unittest.TestCase):
    """``ex:orderInUnit`` has no catalogue source — it stays local.

    The catalogue holds the Units of the series but no Lesson instances
    (``ex:orderInUnit`` has 0 triples there), so the position of a
    Lesson inside its Unit is still derived from the page order.
    """

    def test_the_lesson_keeps_its_local_position(self) -> None:
        identity = _book_identity()
        h = HeadingEvent(
            page_number=11,
            block_id="p0011-r002",
            reading_order=2,
            classification="lesson",
            canonical_key="lesson-1",
            canonical_label_en="Lesson 1",
            canonical_label_vi=None,
            stable_key="GS-LESSON-U5-1",
            raw_text="Lesson 1",
            cleaned_text="Lesson 1",
            confidence=0.95,
        )
        lesson = ClassNode(
            heading=h,
            class_uri=f"{ONTOLOGY_NS}Lesson",
            instance_uri=f"{RESOURCE_NS}GS-LESSON-U5-1",
            parent_uri=f"{RESOURCE_NS}GS-UNIT-5",
            depth=1,
        )
        g = build_triples(
            [lesson],
            [],
            book_identity=identity,
            catalogue_order={(identity.book_uri, 5): 5},
        )
        lesson_uri = URIRef(f"{RESOURCE_NS}GS-LESSON-U5-1")
        values = list(g.objects(lesson_uri, URIRef(ONTOLOGY_NS + "orderInUnit")))
        self.assertEqual(values, [Literal(1)])
        # A Lesson must not carry the Unit's ordering property.
        self.assertEqual(
            list(g.objects(lesson_uri, URIRef(ONTOLOGY_NS + "orderInBook"))),
            [],
        )


class PipelinePassesTheCatalogueOrderTest(unittest.TestCase):
    """The pipeline must hand the catalogue order to the builder.

    A regression guard: the mapping layer was correct, but the pipeline
    never forwarded the catalogue reading, so every publication still
    numbered the Units inside the ingested subset.  The unit tests above
    call ``build_triples`` directly and cannot see a broken wire
    between the pipeline and the builder — this test can.
    """

    def test_the_pipeline_numbers_the_units_by_the_catalogue(self) -> None:
        from src.kb.pipeline import run_pipeline

        identity = _book_identity()
        catalogue = {(identity.book_uri, 5): 5, (identity.book_uri, 10): 10}

        blocks = [
            {
                "block_id": "p0010-r001",
                "page_number": 10,
                "layout": {
                    "reading_order": 1,
                    "bbox": [50.0, 100.0, 550.0, 100.0, 550.0, 120.0,
                             50.0, 120.0],
                    "coordinate_space": "cleaned_image_pixel",
                    "page_height": 1000.0,
                },
                "normalized_text": "Unit 5",
                "raw_text": "Unit 5",
                "content_type": "heading",
                "quality": {"confidence": 0.95},
            },
        ]
        res = run_pipeline(
            blocks,
            dry_run=True,
            run_shacl=False,
            pdf_filename="Tieng-anh-3-Global-Success-Tap-1.pdf",
            catalogue_order=catalogue,
        )
        graph = res["graph"]
        orders = [
            int(o)
            for s, o in graph.subject_objects(
                URIRef(ONTOLOGY_NS + "orderInBook")
            )
            if str(s).endswith("GS-UNIT-5")
        ]
        self.assertEqual(
            orders,
            [5],
            "the pipeline must forward the catalogue order to the builder",
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
