"""PHASE 26b — the parent of a node must respect the range of the TBox.

The defect
----------
``ex:belongsTo`` carries the **direct parent** of a node, and the TBox
declares its range::

    ex:belongsTo  rdfs:range ex:Unit , ex:Lesson ;

The class router decided the parent from the *containment depth* of the
classes alone (``Book -> Unit -> Lesson -> Section/Track -> Activity``),
so it attached an Activity to the Section that happened to precede it —
a "Project", a "Review", a "Fun Time"::

    ex:Activity  ex:belongsTo  ex:Section

No SHACL shape constrains that relation (``ex:ActivityShape`` demands
``ex:partOfUnit`` but not ``ex:belongsTo``), so the gate stayed **green**
while the published hierarchy was wrong.  The evidence is the corpus
itself: the Project heading of a unit became the parent of the Activity
of the *next* page.

The fix
-------
The range is read from the ontology (:mod:`src.ontology.constraints`)
and the router skips a container the property may not point at.  The
Activity then belongs to its Lesson — the container the ontology
allows — and the graph states a relation the TBox allows.

The rule is *not* "a Section has no children": the Section may still
be the parent of a node whose own class allows it.  The rule is the
range of the property that carries the parent link, read from the
ontology, so a new class or a changed range is picked up automatically.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.mapping.triple_builder import (  # noqa: E402
    _may_point_at,
    _property_ranges,
)
from src.ontology.constraints import (  # noqa: E402
    allowed_parents,
    property_ranges,
)
from src.structure.class_router import (  # noqa: E402
    ONTOLOGY_NS,
    RESOURCE_NS,
    route_headings_with_stats,
)
from src.structure.heading_detector import HeadingEvent  # noqa: E402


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


class BelongsToRangeTest(unittest.TestCase):
    """The parent link must point at a class the TBox allows."""

    def test_the_range_is_read_from_the_ontology(self) -> None:
        """The constraint is a property of the ontology, not of the code."""
        ranges = property_ranges("belongsTo")
        self.assertTrue(ranges, "ex:belongsTo must declare a range")
        self.assertIn("Lesson", ranges)
        self.assertIn("Unit", ranges)

    def test_the_allowed_parents_are_the_range_of_the_property(self) -> None:
        self.assertEqual(
            set(allowed_parents("belongsTo") or ()),
            set(property_ranges("belongsTo") or ()),
        )

    def test_an_activity_never_belongs_to_a_section(self) -> None:
        """The defect: an Activity attached to the Section before it."""
        nodes = route_headings_with_stats([
            _heading(10, 0, "unit", "Unit 5", "GS-UNIT-5"),
            _heading(10, 1, "lesson", "Lesson 3", "GS-LESSON-U5-3"),
            _heading(12, 3, "project", "Project", "GS-PROJECT-U5-L3-PROJECT"),
            _heading(13, 1, "activity", "Listen and tick", "GS-ACT-U5-L3-TICK"),
        ])[0]
        activity = next(n for n in nodes if "ACT" in n.instance_uri)
        parent = next(
            (n for n in nodes if n.instance_uri == activity.parent_uri), None
        )
        self.assertIsNotNone(parent, "the activity must have a parent")
        self.assertNotEqual(
            parent.class_uri,
            ONTOLOGY_NS + "Section",
            "ex:belongsTo may not point at a Section",
        )
        self.assertIn(
            parent.class_uri,
            {ONTOLOGY_NS + "Lesson", ONTOLOGY_NS + "Unit"},
        )

    def test_the_section_itself_keeps_its_lesson_as_parent(self) -> None:
        """The Project is a child of its Lesson — that is what it is."""
        nodes = route_headings_with_stats([
            _heading(10, 0, "unit", "Unit 5", "GS-UNIT-5"),
            _heading(10, 1, "lesson", "Lesson 3", "GS-LESSON-U5-3"),
            _heading(12, 3, "project", "Project", "GS-PROJECT-U5-L3-PROJECT"),
        ])[0]
        project = next(n for n in nodes if "PROJECT" in n.instance_uri)
        self.assertEqual(
            project.parent_uri,
            RESOURCE_NS + "GS-LESSON-U5-3",
        )

    def test_a_link_outside_the_range_is_refused(self) -> None:
        """The guard refuses a target whose class is not in the range."""
        class _Node:
            def __init__(self, class_uri: str) -> None:
                self.class_uri = class_uri

        nodes_by_uri = {
            RESOURCE_NS + "GS-SEC": _Node(ONTOLOGY_NS + "Section"),
            RESOURCE_NS + "GS-LESSON": _Node(ONTOLOGY_NS + "Lesson"),
        }
        self.assertFalse(
            _may_point_at(
                RESOURCE_NS + "GS-SEC", "belongsTo", nodes_by_uri
            )
        )
        self.assertTrue(
            _may_point_at(
                RESOURCE_NS + "GS-LESSON", "belongsTo", nodes_by_uri
            )
        )

    def test_an_unknown_target_is_not_refused(self) -> None:
        """No evidence of a violation ⇒ no refusal."""
        self.assertTrue(_may_point_at("urn:unknown", "belongsTo", {}))

    def test_a_property_without_a_range_is_not_constrained(self) -> None:
        self.assertIsNone(_property_ranges("aPropertyTheOntologyDoesNotKnow"))


if __name__ == "__main__":
    unittest.main()
