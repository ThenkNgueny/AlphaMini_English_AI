"""Unittest cho :mod:`src.structure.class_router`."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from src.structure.heading_detector import (
    HeadingEvent,
    detect_headings,
    detect_headings_from_jsonl,
)
from src.structure.class_router import (
    ClassNode,
    ONTOLOGY_NS,
    RESOURCE_NS,
    CLASS_FOR_HEADING,
    _class_depth,
    route_headings,
    route_headings_with_stats,
    nodes_by_class,
)

from tests.canonical_fixtures import canonical_blocks, canonical_stores


def _ev(
    page: int,
    ro: int,
    classification: str,
    canonical_en: str,
    stable_key: str,
    *,
    canonical_key: str | None = None,
    vi: str | None = None,
    raw_text: str | None = None,
    confidence: float = 0.95,
    ocr_corrected: bool = False,
) -> HeadingEvent:
    return HeadingEvent(
        page_number=page,
        block_id=f"b{page}-{ro}",
        reading_order=ro,
        classification=classification,
        canonical_key=canonical_key or f"{classification}-{_slug(canonical_en)}",
        canonical_label_en=canonical_en,
        canonical_label_vi=vi,
        stable_key=stable_key,
        raw_text=raw_text or canonical_en,
        cleaned_text=canonical_en,
        confidence=confidence,
        ocr_corrected=ocr_corrected,
    )


def _slug(s: str) -> str:
    return s.lower().replace(" ", "-").replace(",", "").replace("/", "-")


class ClassURIMappingTest(unittest.TestCase):
    def test_section_uses_ex_section_uri(self):
        self.assertEqual(CLASS_FOR_HEADING["section"], ONTOLOGY_NS + "Section")

    def test_unit_lesson_activity_track(self):
        self.assertEqual(CLASS_FOR_HEADING["unit"], ONTOLOGY_NS + "Unit")
        self.assertEqual(CLASS_FOR_HEADING["lesson"], ONTOLOGY_NS + "Lesson")
        self.assertEqual(CLASS_FOR_HEADING["activity"], ONTOLOGY_NS + "Activity")
        self.assertEqual(CLASS_FOR_HEADING["track"], ONTOLOGY_NS + "Track")

    def test_fun_time_and_review_treated_as_section_variant(self):
        self.assertEqual(CLASS_FOR_HEADING["fun_time"], ONTOLOGY_NS + "Section")
        self.assertEqual(CLASS_FOR_HEADING["review"], ONTOLOGY_NS + "Section")
        self.assertEqual(CLASS_FOR_HEADING["wordlist"], ONTOLOGY_NS + "Section")
        self.assertEqual(CLASS_FOR_HEADING["glossary"], ONTOLOGY_NS + "Section")


class HierarchyResolutionTest(unittest.TestCase):
    def test_root_section_has_no_parent(self):
        nodes = route_headings([_ev(1, 1, "section", "ICONS", "GS-SEC-ICONS")])
        self.assertEqual(len(nodes), 1)
        self.assertIsNone(nodes[0].parent_uri)
        self.assertEqual(nodes[0].depth, 0)

    def test_activity_parented_by_section(self):
        """A Section is a leaf: it cannot hold an Activity.

        The TBox declares ``ex:belongsTo`` with
        ``rdfs:range ex:Unit, ex:Lesson`` — the property that carries
        the *direct parent* of a node may only point at a Unit or a
        Lesson.  A Section ("ICONS", a "Project", a "Review") is a child
        of a Lesson, so it may not be the parent of anything.

        The router used the *depth* of the classes alone, so it attached
        the Activity to the Section and the graph published
        ``ex:Activity ex:belongsTo ex:Section`` — a relation the
        ontology forbids and that **no** SHACL shape constrains, so the
        SHACL gate stayed green while the hierarchy was wrong.

        The Activity now stays without a parent (it has no container the
        ontology allows) and is reported instead of published under a
        parent the source does not show.
        """
        nodes = route_headings([
            _ev(3, 1, "section", "ICONS", "GS-SEC-ICONS"),
            _ev(3, 2, "activity", "Listen and repeat", "GS-ACT-LISTEN-AND-REPEAT"),
        ])
        sec, act = nodes
        self.assertIsNone(sec.parent_uri)
        self.assertIsNone(
            act.parent_uri,
            "ex:belongsTo may only point at a Unit or a Lesson",
        )
        self.assertEqual(act.depth, 0)

    def test_an_activity_under_a_lesson_keeps_the_lesson_as_parent(self):
        """The Lesson is the container the ontology allows."""
        nodes = route_headings([
            _ev(3, 1, "unit", "Unit 1", "GS-UNIT-1"),
            _ev(3, 2, "lesson", "Lesson 1", "GS-LESSON-1"),
            _ev(3, 3, "section", "ICONS", "GS-SEC-ICONS"),
            _ev(3, 4, "activity", "Listen and repeat", "GS-ACT-LISTEN-AND-REPEAT"),
        ])
        lesson = nodes[1]
        act = nodes[3]
        self.assertEqual(act.parent_uri, lesson.instance_uri)
        self.assertEqual(act.depth, lesson.depth + 1)

    def test_multiple_activities_share_section_parent(self):
        """Several Activities of one Section share the same parent."""
        nodes = route_headings([
            _ev(3, 1, "unit", "Unit 1", "GS-UNIT-1"),
            _ev(3, 2, "lesson", "Lesson 1", "GS-LESSON-1"),
            _ev(3, 3, "section", "ICONS", "GS-SEC-ICONS"),
            _ev(3, 4, "activity", "Listen and repeat", "GS-ACT-LISTEN-AND-REPEAT"),
            _ev(3, 5, "activity", "Point and say", "GS-ACT-POINT-AND-SAY"),
            _ev(3, 6, "activity", "Listen and chant", "GS-ACT-LISTEN-AND-CHANT"),
        ])
        lesson = nodes[1]
        acts = [n for n in nodes if n.classification == "activity"]
        self.assertEqual(len(acts), 3)
        for act in acts:
            self.assertEqual(act.parent_uri, lesson.instance_uri)

    def test_unit_under_section_then_activity_under_unit(self):
        """A Unit is never contained by a Section.

        The ontology puts the containment levels in a fixed order::

            Book -> Unit -> Lesson -> Section / Track -> Activity

        ``ex:SectionShape`` documents a Section as "Mục con của Lesson"
        (a child of a Lesson), so a Section cannot contain a Unit.  The
        router used to attach every heading to whichever heading came
        before it in the PDF, which made "Unit 1" a child of a Section
        whenever the section heading was read first.
        """
        nodes = route_headings([
            _ev(4, 1, "section", "Unit 1", "GS-SEC-UNIT-1"),
            _ev(4, 2, "unit", "1", "GS-UNIT-1"),
            _ev(4, 3, "activity", "Listen and repeat", "GS-ACT-LISTEN-AND-REPEAT"),
        ])
        sec, unit, act = nodes
        self.assertEqual(sec.classification, "section")
        self.assertIsNone(
            unit.parent_uri,
            "a Unit must not be contained by a Section",
        )
        self.assertEqual(unit.depth, 0)
        self.assertEqual(act.parent_uri, unit.instance_uri)
        self.assertEqual(act.depth, 1)

    def test_a_lesson_is_never_contained_by_a_deeper_container(self):
        """A Lesson hangs under a Unit, never under a Section or an Activity.

        ``ex:LessonShape`` requires ``ex:partOfUnit`` (-> ``ex:Unit``), so
        a Lesson whose container is not a Unit cannot satisfy its shape.
        """
        nodes = route_headings([
            _ev(4, 1, "section", "ICONS", "GS-SEC-ICONS"),
            _ev(4, 2, "lesson", "Lesson 1", "GS-LESSON-1"),
            _ev(4, 3, "unit", "1", "GS-UNIT-1"),
        ])
        sec, lesson, unit = nodes
        self.assertIsNone(lesson.parent_uri)
        self.assertIsNone(unit.parent_uri)
        self.assertEqual(sec.parent_uri, None)


class OrphanHeadingTest(unittest.TestCase):
    """A heading without a container cannot satisfy its SHACL shape.

    A *continuation page* repeats a ``Track`` label, but the ``Lesson 1``
    banner that contains it lives on the previous page.  When that page
    is not part of the Dataset the Track has no container, and
    ``ex:TrackShape`` (which demands ``ex:partOfUnit`` and
    ``ex:belongsTo``) can never be satisfied.  Publishing it would make
    the whole Dataset fail the SHACL gate.
    """

    def test_a_track_without_a_container_is_dropped(self):
        nodes, stats = route_headings_with_stats(
            [_ev(35, 2, "track", "Track", "GS-TRACK-P0035-R0002")]
        )
        self.assertEqual(nodes, [])
        self.assertEqual(stats["dropped_orphans"], 1)
        self.assertEqual(
            stats["orphan_instances"],
            [RESOURCE_NS + "GS-TRACK-P0035-R0002"],
        )

    def test_a_track_under_a_lesson_is_kept(self):
        """A Track under a Lesson that sits under a Unit is kept.

        ``ex:TrackShape`` demands **both** ``ex:partOfUnit`` (-> ``ex:Unit``)
        and ``ex:belongsTo`` (-> ``ex:Lesson``), so the Track is only
        publishable when *both* ancestors are present.  The Unit ancestor
        is what distinguishes this case from
        :meth:`test_a_track_without_a_unit_ancestor_is_dropped`.
        """
        nodes, stats = route_headings_with_stats([
            _ev(68, 1, "unit", "Unit 10", "GS-UNIT-10"),
            _ev(68, 5, "lesson", "Lesson 1", "GS-LESSON-1"),
            _ev(68, 8, "track", "Track", "GS-TRACK-P0068-R0008"),
        ])
        self.assertEqual(len(nodes), 3)
        self.assertEqual(stats["dropped_orphans"], 0)
        self.assertEqual(
            nodes[2].parent_uri, RESOURCE_NS + "GS-LESSON-1"
        )

    def test_a_track_without_a_unit_ancestor_is_dropped(self):
        """A Track whose Lesson has no Unit ancestor cannot satisfy the shape.

        ``ex:TrackShape`` requires ``ex:partOfUnit`` (-> ``ex:Unit``) with
        ``sh:minCount 1``, and ``ex:LessonShape`` requires it too.  A Lesson
        that is not under a Unit therefore cannot give its Track the
        required link, so both are dropped and the reasons are reported —
        a parent relation is never invented.
        """
        nodes, stats = route_headings_with_stats([
            _ev(35, 1, "lesson", "Lesson 1", "GS-LESSON-1"),
            _ev(35, 2, "track", "Track", "GS-TRACK-P0035-R0002"),
        ])
        self.assertEqual(
            [n.instance_uri for n in nodes],
            [],
            "an unplaceable Lesson and its Track must not be published",
        )
        self.assertEqual(stats["dropped_orphans"], 2)
        self.assertEqual(
            stats["orphan_instances"],
            [RESOURCE_NS + "GS-LESSON-1", RESOURCE_NS + "GS-TRACK-P0035-R0002"],
        )
        self.assertEqual(
            stats["unplaced_reasons"][RESOURCE_NS + "GS-LESSON-1"],
            ["partOfUnit"],
        )
        # The Track loses both links: its own ``ex:partOfUnit`` is missing
        # and its ``ex:belongsTo`` target (the Lesson) was dropped too.
        self.assertEqual(
            sorted(stats["unplaced_reasons"][RESOURCE_NS + "GS-TRACK-P0035-R0002"]),
            ["belongsTo", "partOfUnit"],
        )

    def test_an_orphan_activity_is_dropped(self):
        """``ex:ActivityShape`` also demands ``ex:partOfUnit``."""
        nodes, stats = route_headings_with_stats(
            [_ev(9, 1, "activity", "Listen and repeat", "GS-ACT-X")]
        )
        self.assertEqual(nodes, [])
        self.assertEqual(stats["dropped_orphans"], 1)

    def test_route_headings_keeps_its_legacy_contract(self):
        """``route_headings`` must not change behaviour for callers."""
        nodes = route_headings(
            [_ev(35, 2, "track", "Track", "GS-TRACK-P0035-R0002")]
        )
        self.assertEqual(len(nodes), 1)
        self.assertIsNone(nodes[0].parent_uri)


class StableURITest(unittest.TestCase):
    def test_instance_uri_is_resource_ns_plus_stable_key(self):
        nodes = route_headings([_ev(3, 1, "activity", "Listen and repeat", "GS-ACT-LISTEN-AND-REPEAT")])
        n = nodes[0]
        self.assertEqual(n.instance_uri, RESOURCE_NS + "GS-ACT-LISTEN-AND-REPEAT")
        self.assertEqual(n.class_uri, ONTOLOGY_NS + "Activity")

    def test_repeated_event_yields_same_instance_uri(self):
        a = _ev(3, 1, "activity", "Listen and repeat", "GS-ACT-LISTEN-AND-REPEAT")
        b = _ev(5, 1, "activity", "Listen and repeat", "GS-ACT-LISTEN-AND-REPEAT")
        ns = route_headings([a, b])
        self.assertEqual(ns[0].instance_uri, ns[1].instance_uri)


class GroupByClassificationTest(unittest.TestCase):
    def test_groups_by_heading_classification(self):
        nodes = route_headings([
            _ev(3, 1, "section", "ICONS", "GS-SEC-ICONS"),
            _ev(3, 2, "activity", "Listen and repeat", "GS-ACT-LISTEN-AND-REPEAT"),
            _ev(3, 3, "activity", "Point and say", "GS-ACT-POINT-AND-SAY"),
        ])
        grp = nodes_by_class(nodes)
        self.assertIn("section", grp)
        self.assertIn("activity", grp)
        self.assertEqual(len(grp["activity"]), 2)
        self.assertEqual(len(grp["section"]), 1)


class ToDictTest(unittest.TestCase):
    def test_to_dict_has_required_keys(self):
        nodes = route_headings([_ev(3, 1, "activity", "Listen and repeat", "GS-ACT-LISTEN-AND-REPEAT")])
        d = nodes[0].to_dict()
        for k in ("class", "instance", "parent", "stable_key", "page_number",
                  "reading_order", "confidence", "ocr_corrected", "raw_text"):
            self.assertIn(k, d)
        self.assertEqual(d["class"], ONTOLOGY_NS + "Activity")


class RealCanonicalStoreRegressionTest(unittest.TestCase):
    """Route trên canonical store thật (layout ONE).

    Fixture cũ trỏ layout legacy (``s-<sha32>/f-<fp>/<run>/blocks.jsonl``)
    — layout đó **không còn trên đĩa** ⇒ test **skip** mà không ai biết.
    """

    @classmethod
    def setUpClass(cls):
        cls.stores = [
            (d, canonical_blocks(d))
            for d in canonical_stores()
        ]
        cls.stores = [(d, b) for d, b in cls.stores if b]
        if not cls.stores:
            raise unittest.SkipTest("no canonical store with blocks on disk")

    def test_route_canonical_store_yields_expected_layout(self):
        for d, blocks in self.stores:
            with self.subTest(canonical=d.name):
                events = detect_headings(blocks)
                nodes = route_headings(events)
                self.assertGreater(len(nodes), 0, f"no node routed in {d.name}")
                # Mỗi node phải có parent **không sâu hơn** chính nó:
                # containment level của lớp ontology quyết định.
                by_uri = {n.instance_uri: n for n in nodes}
                for n in nodes:
                    if n.parent_uri is None:
                        continue
                    parent = by_uri.get(n.parent_uri)
                    self.assertIsNotNone(parent, f"dangling parent {n.parent_uri}")
                    self.assertLess(
                        _class_depth(parent.class_uri),
                        _class_depth(n.class_uri),
                        f"{n.instance_uri} ({n.class_uri}) is contained by "
                        f"{parent.instance_uri} ({parent.class_uri}) — "
                        f"the hierarchy is inverted",
                    )


if __name__ == "__main__":
    unittest.main()
