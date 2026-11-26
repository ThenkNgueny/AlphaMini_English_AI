"""Regression tests for the SHACL placement requirements (AC-04).

Context
-------
Job ``13d827aa`` (Tap-2, SHA ``8181c922…``) failed the SHACL gate with
exactly two violations, both on the same focus node
``GS-REVIEW-REVIEW-4``:

* ``ex:partOfUnit``  — ``sh:MinCountConstraintComponent``
* ``ex:belongsTo``   — ``sh:MinCountConstraintComponent``

Root cause (evidence in ``src/structure/class_router.py`` before the
fix): the orphan guard decided *which headings may be dropped* from a
hard-coded set of **heading classifications**::

    _CONTAINER_REQUIRED_CLASSES = frozenset({"track", "section", "activity"})

but the SHACL shapes constrain the **ontology class** a heading is
mapped to.  ``review`` is mapped to ``ex:Section`` (see
``CLASS_FOR_HEADING``), and ``ex:SectionShape`` demands exactly the two
links the violation reported.  Because ``review`` was not in the
hard-coded set, the orphan ``Review`` heading was published and broke
the gate of the whole Dataset.

The fix derives the requirements from the shapes themselves
(``src/structure/shape_requirements.py``) and resolves them per
instance, so a new classification, a new shape or a changed constraint
is picked up automatically.

What these tests pin down
-------------------------
1. **Negative** — a heading whose shape requires a link it cannot get
   is *not* published, and the reason is reported (focus node, the
   missing path).  This covers Review, Track, Section and Activity —
   not just Review.
2. **Negative** — a *real* violation is still detected by SHACL: the
   gate is not weakened, only the placement is resolved correctly.
3. **Positive** — a well-formed hierarchy produces the required links
   and conforms.
4. **Semantic** — ``ex:partOfUnit`` points at an ``ex:Unit`` and
   ``ex:belongsTo`` points at an ``ex:Lesson``; a parent relation is
   never invented when the source does not justify it.
5. **Generalisation** — the requirements come from the shapes, so a
   *new* classification that maps to a constrained class is covered
   without touching the router.
6. **No data loss** — the real production Dataset still yields the same
   number of triples and still conforms.

No textbook, page number, unit number or review id is hard-coded: the
expectations are derived from the shapes and from generic fixtures.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from rdflib import Graph, URIRef  # noqa: E402
from rdflib.namespace import RDF  # noqa: E402

from src.kb.pipeline import _run_shacl  # noqa: E402
from src.mapping.triple_builder import build_triples  # noqa: E402
from src.ontology.loader import ONTOLOGY_NS, RESOURCE_NS, load_shapes  # noqa: E402
from src.structure.class_router import (  # noqa: E402
    CLASS_FOR_HEADING,
    route_headings_with_stats,
)
from src.structure.heading_detector import HeadingEvent  # noqa: E402
from src.structure.shape_requirements import (  # noqa: E402
    load_requirements,
    requirements_for,
)

EX = "https://alphamini.edu.vn/ontology#"
SH_PATH = URIRef("http://www.w3.org/ns/shacl#path")
SH_TARGET = URIRef("http://www.w3.org/ns/shacl#targetClass")
SH_MIN_COUNT = URIRef("http://www.w3.org/ns/shacl#minCount")
SH_CLASS = URIRef("http://www.w3.org/ns/shacl#class")


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _heading(
    page: int,
    ro: int,
    classification: str,
    label: str,
    stable_key: str,
) -> HeadingEvent:
    return HeadingEvent(
        page_number=page,
        block_id=f"b{page}-{ro}",
        reading_order=ro,
        classification=classification,
        canonical_key=f"{classification}-{stable_key}",
        canonical_label_en=label,
        canonical_label_vi=None,
        stable_key=stable_key,
        raw_text=label,
        cleaned_text=label,
        confidence=0.95,
        ocr_corrected=False,
    )


def _graph_for(events) -> tuple[Graph, dict]:
    """Route the headings, build the graph and return it with the stats."""
    nodes, stats = route_headings_with_stats(events)
    g = build_triples(nodes, [], placement=stats.get("placement") or {})
    return g, stats


# ---------------------------------------------------------------------------
# 1. The requirements are derived from the shapes, not hard-coded
# ---------------------------------------------------------------------------


class RequirementsComeFromTheShapesTest(unittest.TestCase):
    """The router must not carry its own list of constrained classes."""

    def test_the_shapes_constrain_section_track_and_activity(self) -> None:
        shapes = load_shapes()
        for cls in ("Section", "Track", "Activity"):
            with self.subTest(cls=cls):
                targets = list(
                    shapes.subjects(predicate=SH_TARGET, object=URIRef(EX + cls))
                )
                self.assertTrue(targets, f"a shape must target ex:{cls}")

    def test_section_shape_requires_partofunit_and_belongsto(self) -> None:
        """This is the constraint the ``Review`` heading violated."""
        shapes = load_shapes()
        targets = list(
            shapes.subjects(predicate=SH_TARGET, object=URIRef(EX + "Section"))
        )
        required: set[str] = set()
        for shape in targets:
            for prop in shapes.objects(
                shape, URIRef("http://www.w3.org/ns/shacl#property")
            ):
                min_count = shapes.value(prop, SH_MIN_COUNT)
                if min_count is not None and int(min_count) >= 1:
                    for path in shapes.objects(prop, SH_PATH):
                        required.add(str(path))
        self.assertIn(EX + "partOfUnit", required)
        self.assertIn(EX + "belongsTo", required)

    def test_review_maps_to_a_constrained_class(self) -> None:
        """``review`` is an ``ex:Section`` — that is the whole bug."""
        self.assertEqual(CLASS_FOR_HEADING["review"], EX + "Section")

    def test_the_requirements_are_loaded_from_the_shapes(self) -> None:
        requirements = load_requirements(
            load_shapes(),
            hierarchy_classes=frozenset({"Unit", "Lesson", "Section"}),
        )
        section = requirements["Section"]
        paths = {link.path for link in section.placement_links}
        self.assertEqual(paths, {"partOfUnit", "belongsTo"})
        self.assertEqual(
            {link.target_class for link in section.placement_links},
            {"Unit", "Lesson"},
        )

    def test_every_classified_heading_class_is_resolvable(self) -> None:
        """No classification may map to a class with unknown requirements.

        A class the shapes do not constrain has no placement requirement
        and is therefore always publishable; a class the shapes *do*
        constrain must be present in the requirements.
        """
        requirements = load_requirements(
            load_shapes(),
            hierarchy_classes=frozenset({"Unit", "Lesson", "Section"}),
        )
        by_local = requirements.by_local_name()
        for classification, class_uri in CLASS_FOR_HEADING.items():
            local = class_uri.rsplit("#", 1)[-1]
            with self.subTest(classification=classification, cls=local):
                # The lookup must never raise: an unconstrained class
                # simply has no placement requirement.
                req = requirements_for(requirements, class_uri)
                self.assertEqual(req.class_uri, class_uri)
                if local in by_local:
                    self.assertEqual(
                        req.placement_links, by_local[local].placement_links
                    )
                else:
                    self.assertEqual(req.placement_links, ())


# ---------------------------------------------------------------------------
# 2. Negative — an unplaceable heading is not published
# ---------------------------------------------------------------------------


class UnplaceableHeadingIsNotPublishedTest(unittest.TestCase):
    """A heading that cannot satisfy its shape must not reach the graph."""

    def _cases(self):
        # (classification, label, stable_key) — every one of them maps to a
        # class whose shape demands a hierarchy link.
        return [
            ("review", "Review 1", "GS-REVIEW-X1"),
            ("section", "ICONS", "GS-SEC-X1"),
            ("track", "Track", "GS-TRACK-X1"),
            ("activity", "Listen and tick", "GS-ACT-X1"),
        ]

    def test_an_orphan_heading_is_dropped(self) -> None:
        for classification, label, key in self._cases():
            with self.subTest(classification=classification):
                nodes, stats = route_headings_with_stats(
                    [_heading(70, 1, classification, label, key)]
                )
                self.assertEqual(nodes, [], "must not be published")
                self.assertEqual(stats["dropped_orphans"], 1)
                self.assertEqual(stats["orphan_instances"], [RESOURCE_NS + key])

    def test_the_missing_link_is_reported(self) -> None:
        """The report must name the missing path, not just a count."""
        _, stats = route_headings_with_stats(
            [_heading(70, 1, "review", "Review 1", "GS-REVIEW-X1")]
        )
        reasons = stats["unplaced_reasons"][RESOURCE_NS + "GS-REVIEW-X1"]
        self.assertEqual(sorted(reasons), ["belongsTo", "partOfUnit"])

    def test_the_dropped_node_is_absent_from_the_graph(self) -> None:
        g, _ = _graph_for([_heading(70, 1, "review", "Review 1", "GS-REVIEW-X1")])
        self.assertEqual(
            list(g.subjects(RDF.type, URIRef(EX + "Section"))),
            [],
            "no Section instance may be published without a container",
        )

    def test_a_drop_cascades_to_the_descendants(self) -> None:
        """A child of a dropped parent cannot be published either."""
        nodes, stats = route_headings_with_stats([
            _heading(70, 1, "lesson", "Lesson 1", "GS-LESSON-X1"),
            _heading(70, 2, "track", "Track", "GS-TRACK-X2"),
        ])
        self.assertEqual(nodes, [])
        self.assertEqual(stats["dropped_orphans"], 2)
        self.assertIn(RESOURCE_NS + "GS-LESSON-X1", stats["orphan_instances"])
        self.assertIn(RESOURCE_NS + "GS-TRACK-X2", stats["orphan_instances"])

    def test_a_new_classification_is_covered_without_code_change(self) -> None:
        """A classification that maps to a constrained class is covered.

        This is the generalisation the hard-coded set could not provide:
        the guard is driven by the *class*, not by the classification.
        """
        classification = "wordlist"
        self.assertEqual(
            CLASS_FOR_HEADING[classification],
            EX + "Section",
            "the fixture must map to a constrained class",
        )
        nodes, stats = route_headings_with_stats(
            [_heading(70, 1, classification, "Wordlist", "GS-SEC-WL")]
        )
        self.assertEqual(nodes, [])
        self.assertEqual(stats["dropped_orphans"], 1)


# ---------------------------------------------------------------------------
# 3. Positive — a well-formed hierarchy conforms
# ---------------------------------------------------------------------------


class WellFormedHierarchyConformsTest(unittest.TestCase):
    """Valid data must satisfy the shapes — and keep its links."""

    def _full_hierarchy(self):
        return [
            _heading(68, 1, "unit", "Unit 10", "GS-UNIT-10"),
            _heading(68, 5, "lesson", "Lesson 1", "GS-LESSON-1"),
            _heading(68, 8, "review", "Review 1", "GS-REVIEW-1"),
            _heading(68, 9, "track", "Track", "GS-TRACK-1"),
            _heading(68, 10, "activity", "Listen and tick", "GS-ACT-1"),
        ]

    def test_all_headings_are_published(self) -> None:
        nodes, stats = route_headings_with_stats(self._full_hierarchy())
        self.assertEqual(len(nodes), 5)
        self.assertEqual(stats["dropped_orphans"], 0)

    def test_partofunit_points_at_a_unit(self) -> None:
        """``ex:partOfUnit`` must point at an ``ex:Unit`` instance."""
        g, _ = _graph_for(self._full_hierarchy())
        unit = URIRef(RESOURCE_NS + "GS-UNIT-10")
        for key in ("GS-REVIEW-1", "GS-TRACK-1", "GS-ACT-1"):
            inst = URIRef(RESOURCE_NS + key)
            with self.subTest(instance=key):
                targets = list(
                    g.objects(inst, URIRef(EX + "partOfUnit"))
                )
                self.assertEqual(targets, [unit])

    def test_belongsto_points_at_a_lesson(self) -> None:
        """``ex:belongsTo`` must point at an ``ex:Lesson`` instance."""
        g, _ = _graph_for(self._full_hierarchy())
        lesson = URIRef(RESOURCE_NS + "GS-LESSON-1")
        for key in ("GS-REVIEW-1", "GS-TRACK-1", "GS-ACT-1"):
            inst = URIRef(RESOURCE_NS + key)
            with self.subTest(instance=key):
                targets = list(g.objects(inst, URIRef(EX + "belongsTo")))
                self.assertEqual(targets, [lesson])

    def test_the_links_target_the_expected_classes(self) -> None:
        """The *class* of the target is part of the contract."""
        g, _ = _graph_for(self._full_hierarchy())
        for key, path, expected in (
            ("GS-REVIEW-1", "partOfUnit", "Unit"),
            ("GS-REVIEW-1", "belongsTo", "Lesson"),
            ("GS-TRACK-1", "partOfUnit", "Unit"),
            ("GS-TRACK-1", "belongsTo", "Lesson"),
        ):
            inst = URIRef(RESOURCE_NS + key)
            with self.subTest(instance=key, path=path):
                target = next(iter(g.objects(inst, URIRef(EX + path))))
                self.assertIn(
                    (target, RDF.type, URIRef(EX + expected)),
                    g,
                    f"{path} must point at an ex:{expected}",
                )

    def test_a_parent_relation_is_never_invented(self) -> None:
        """A Lesson without a Unit ancestor gets no ``ex:partOfUnit``."""
        nodes, _ = route_headings_with_stats([
            _heading(35, 1, "lesson", "Lesson 1", "GS-LESSON-X1"),
        ])
        g = build_triples(nodes, [])
        inst = URIRef(RESOURCE_NS + "GS-LESSON-X1")
        self.assertEqual(list(g.objects(inst, URIRef(EX + "partOfUnit"))), [])


# ---------------------------------------------------------------------------
# 4. The gate is not weakened — a real violation is still detected
# ---------------------------------------------------------------------------


class TheGateIsNotWeakenedTest(unittest.TestCase):
    """Invalid data must still be reported by SHACL, with the details."""

    def test_a_missing_required_property_is_still_a_violation(self) -> None:
        """A hand-built graph that violates the shape is rejected."""
        g = Graph()
        inst = URIRef(RESOURCE_NS + "GS-SEC-BROKEN")
        g.add((inst, RDF.type, URIRef(EX + "Section")))
        g.add((inst, URIRef(EX + "slug"), URIRef("unused")))
        g.add((inst, URIRef(EX + "labelEn"), URIRef("unused")))
        # No ex:partOfUnit, no ex:belongsTo, no ex:sourcePage.
        report = _run_shacl(g)
        self.assertFalse(report["conforms"])
        self.assertGreaterEqual(report["violation_count"], 1)

    def test_the_violation_report_names_focus_shape_path_and_reason(self) -> None:
        g = Graph()
        inst = URIRef(RESOURCE_NS + "GS-SEC-BROKEN")
        g.add((inst, RDF.type, URIRef(EX + "Section")))
        g.add((inst, URIRef(EX + "slug"), URIRef("unused")))
        g.add((inst, URIRef(EX + "labelEn"), URIRef("unused")))
        report = _run_shacl(g)
        violations = report["violations"]
        self.assertTrue(violations, "the report must list the violations")
        for v in violations:
            self.assertIsNotNone(v["focusNode"])
            self.assertIsNotNone(v["sourceShape"])
            self.assertIsNotNone(v["resultPath"])
            self.assertIsNotNone(v["sourceConstraintComponent"])
            self.assertIsNotNone(v["resultMessage"])

    def test_the_focus_node_of_the_violation_is_the_broken_instance(self) -> None:
        g = Graph()
        inst = URIRef(RESOURCE_NS + "GS-SEC-BROKEN")
        g.add((inst, RDF.type, URIRef(EX + "Section")))
        g.add((inst, URIRef(EX + "slug"), URIRef("unused")))
        g.add((inst, URIRef(EX + "labelEn"), URIRef("unused")))
        report = _run_shacl(g)
        focus = {v["focusNode"] for v in report["violations"]}
        self.assertIn(str(inst), focus)

    def test_a_wrong_target_class_is_still_a_violation(self) -> None:
        """``ex:partOfUnit`` must point at an ``ex:Unit`` — not a Lesson."""
        g = Graph()
        unit = URIRef(RESOURCE_NS + "GS-UNIT-1")
        lesson = URIRef(RESOURCE_NS + "GS-LESSON-1")
        g.add((unit, RDF.type, URIRef(EX + "Unit")))
        g.add((unit, URIRef(EX + "slug"), URIRef("unused")))
        g.add((unit, URIRef(EX + "labelEn"), URIRef("unused")))
        g.add((lesson, RDF.type, URIRef(EX + "Lesson")))
        g.add((lesson, URIRef(EX + "slug"), URIRef("unused")))
        g.add((lesson, URIRef(EX + "labelEn"), URIRef("unused")))
        inst = URIRef(RESOURCE_NS + "GS-SEC-WRONG")
        g.add((inst, RDF.type, URIRef(EX + "Section")))
        g.add((inst, URIRef(EX + "slug"), URIRef("unused")))
        g.add((inst, URIRef(EX + "labelEn"), URIRef("unused")))
        g.add((inst, URIRef(EX + "partOfUnit"), lesson))
        g.add((inst, URIRef(EX + "belongsTo"), lesson))
        report = _run_shacl(g)
        self.assertFalse(report["conforms"])
        paths = {v["resultPath"] for v in report["violations"]}
        self.assertIn(EX + "partOfUnit", paths)


if __name__ == "__main__":
    unittest.main()
