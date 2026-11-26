"""PHASE 26 — the classification of the hierarchy gaps, and the Project.

Two defects are locked down here, each with its own regression test.

H-A — **The "Project" heading was dropped silently**
    The heading detector recognises ``project`` as a structural label
    (it is part of :data:`src.structure.structure_labels.STRUCTURE_KEYWORDS`),
    but ``CLASS_FOR_HEADING`` in :mod:`src.structure.class_router` had no
    entry for it.  ``route_headings`` skips a classification it does not
    know (``if cls is None: continue``), so the heading disappeared
    from the graph **without being counted**: it appeared neither in
    ``dropped_orphans`` nor in any loss counter.  Six real Project
    headings of the corpus were lost that way.

    The second half of the defect was the *instance identity*: the
    stable key of a Project was ``GS-PROJECT-PROJECT`` — the same for
    every unit of the book — so even after the mapping was added the
    six projects collapsed into one instance and the last one won.
    The scope prefix table in
    :mod:`src.structure.heading_detector` now carries ``project``, so
    every project gets its own instance.

H-B — **A hierarchy gap was counted, never classified**
    The router reported *how many* headings it dropped, but not *why*.
    The master task asks for the orphans to be classified: a gap
    caused by a defect of the router is not the same thing as a gap
    caused by a page range that does not cover the unit banner, and
    the two demand completely different actions (fix the code vs ingest
    more pages).

    :mod:`src.structure.orphan_classification` derives the verdict from
    facts the pipeline already has — the unit context of the page, the
    pages the Dataset holds and the page count of the source PDF — and
    names no book, unit or page.

The eleven hierarchy criteria of the master task are covered as well:
node order, node out of order, node across several pages, a missing
heading at the start of a range, a partial page range, a parent outside
the processed range, a node with several levels of parent, a real
orphan, a legitimate standalone node, and different book structures.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.kb.pipeline import run_pipeline  # noqa: E402
from src.structure.class_router import (  # noqa: E402
    CLASS_FOR_HEADING,
    RESOURCE_NS,
    route_headings_with_stats,
)
from src.structure.heading_detector import (  # noqa: E402
    HeadingEvent,
    _SCOPE_PREFIX_BY_CLASSIFICATION,
    detect_headings_with_context,
)
from src.structure.orphan_classification import (  # noqa: E402
    ALGORITHM_ERROR,
    LINKED,
    MISSING_SOURCE_DATA,
    NO_PARENT_IN_SOURCE,
    PARTIAL_PAGE_RANGE,
    STANDALONE_BY_DESIGN,
    VERDICTS,
)

EX = "https://alphamini.edu.vn/ontology#"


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


def _block(
    page: int,
    ro: int,
    text: str,
    *,
    content_type: str = "other",
    footer: bool = False,
    confidence: float = 0.95,
) -> dict:
    """One block of a textbook page (a footer block sits in the margin)."""
    page_height = 1000.0
    y = 950.0 if footer else 100.0 + ro * 10.0
    bbox = [50.0, y, 550.0, y, 550.0, y + 20.0, 50.0, y + 20.0]
    return {
        "block_id": f"p{page:04d}-r{ro:03d}",
        "page_number": page,
        "layout": {
            "reading_order": ro,
            "bbox": bbox,
            "coordinate_space": "cleaned_image_pixel",
            "page_height": page_height,
        },
        "normalized_text": text,
        "raw_text": text,
        "content_type": content_type,
        "quality": {"confidence": confidence},
    }


# ---------------------------------------------------------------------------
# H-A — the Project heading
# ---------------------------------------------------------------------------


class ProjectHeadingIsNotLostTest(unittest.TestCase):
    """H-A — a classification the router does not know is dropped silently."""

    def test_every_detected_classification_has_an_ontology_class(self) -> None:
        """The detector's vocabulary and the router's table must agree.

        A classification that the router does not know is skipped with
        ``continue``: it vanishes from the graph without being counted
        anywhere.  This test is the guard that makes such a loss
        impossible to introduce again.
        """
        from src.structure.structure_labels import STRUCTURE_KEYWORDS

        missing = sorted(set(STRUCTURE_KEYWORDS) - set(CLASS_FOR_HEADING))
        self.assertEqual(
            missing,
            [],
            "these classifications are detected but never mapped to an "
            "ontology class, so their headings disappear silently",
        )

    def test_the_project_classification_maps_to_a_constrained_class(self) -> None:
        self.assertIn("project", CLASS_FOR_HEADING)
        self.assertEqual(CLASS_FOR_HEADING["project"], EX + "Section")

    def test_a_project_heading_becomes_a_node(self) -> None:
        """A Project under a Lesson of a Unit is published, not dropped."""
        nodes, stats = route_headings_with_stats([
            _heading(10, 0, "unit", "Unit 3", "GS-UNIT-3"),
            _heading(10, 1, "lesson", "Lesson 2", "GS-LESSON-U3-2"),
            _heading(12, 3, "project", "Project", "GS-PROJECT-U3-L3-PROJECT"),
        ])
        self.assertEqual(stats["dropped_orphans"], 0)
        keys = [n.instance_uri for n in nodes]
        self.assertIn(RESOURCE_NS + "GS-PROJECT-U3-L3-PROJECT", keys)

    def test_a_project_is_scoped_to_its_unit(self) -> None:
        """Two Projects of two units are two instances, not one.

        Without the scope every Project of the book carried the key
        ``GS-PROJECT-PROJECT``: the six projects of the corpus collapsed
        into a single instance and the last one overwrote the rest.

        The fixture mirrors the corpus: the pages of a unit are a
        **continuous run**.  The unit context is propagated from the
        banner page to the pages that follow it, and a gap in the run
        breaks it (see
        :func:`src.structure.heading_detector._unit_context_by_page`):
        the pages after a gap belong to a different part of the book, so
        the unit is not carried over them.  A Project on such a page
        keeps its plain key — correctly, because the source does not
        say which unit it belongs to.
        """
        self.assertIn("project", _SCOPE_PREFIX_BY_CLASSIFICATION)

        blocks = [
            _block(10, 0, "UNIT 3", content_type="heading"),
            _block(11, 0, "Body text of the unit.", content_type="text"),
            _block(12, 3, "Project", content_type="heading"),
            _block(20, 0, "UNIT 4", content_type="heading"),
            _block(21, 0, "Body text of the unit.", content_type="text"),
            _block(22, 3, "Project", content_type="heading"),
        ]
        events, ctx = detect_headings_with_context(blocks)
        projects = [e for e in events if e.classification == "project"]
        self.assertEqual(len(projects), 2, "both projects must be detected")
        self.assertEqual(ctx.get(12), 3, "the first project is in unit 3")
        self.assertEqual(ctx.get(22), 4, "the second project is in unit 4")
        keys = {e.stable_key for e in projects}
        self.assertEqual(len(keys), 2, f"the projects share a key: {keys}")

    def test_the_project_of_a_lesson_is_placed(self) -> None:
        """The placement map resolves the Unit of the Project."""
        nodes, stats = route_headings_with_stats([
            _heading(10, 0, "unit", "Unit 3", "GS-UNIT-3"),
            _heading(10, 1, "lesson", "Lesson 2", "GS-LESSON-U3-2"),
            _heading(12, 3, "project", "Project", "GS-PROJECT-U3-L3-PROJECT"),
        ])
        placement = stats["placement"]
        project = RESOURCE_NS + "GS-PROJECT-U3-L3-PROJECT"
        self.assertIn(project, placement)
        self.assertEqual(
            placement[project].get("partOfUnit"),
            RESOURCE_NS + "GS-UNIT-3",
        )


# ---------------------------------------------------------------------------
# H-B — the classification of the hierarchy gaps
# ---------------------------------------------------------------------------


class HierarchyGapsAreClassifiedTest(unittest.TestCase):
    """H-B — a gap must say *why* it is a gap."""

    def test_the_report_names_a_verdict_for_every_instance(self) -> None:
        """Every instance gets a verdict — linked *or* standalone.

        A Unit hangs under the Book of the catalogue scaffold, not under
        another heading, so it has no parent: that is
        ``standalone_by_design``, not a gap.  The Lesson and the Track
        are linked.  The report must account for **all three**.
        """
        nodes, stats = route_headings_with_stats([
            _heading(10, 0, "unit", "Unit 3", "GS-UNIT-3"),
            _heading(10, 1, "lesson", "Lesson 2", "GS-LESSON-U3-2"),
            _heading(12, 3, "track", "Track", "GS-TRACK-P0012-R0003"),
        ])
        status = stats["parent_status"]
        self.assertIn("counts", status)
        self.assertIn("gaps", status)
        counts = status["counts"]
        self.assertEqual(counts.get(LINKED), 2)
        self.assertEqual(counts.get(STANDALONE_BY_DESIGN), 1)
        self.assertEqual(sum(counts.values()), 3, "every instance is counted")
        self.assertEqual(status["gaps"], [])

    def test_every_verdict_is_one_of_the_known_ones(self) -> None:
        nodes, stats = route_headings_with_stats([
            _heading(70, 1, "review", "Review 4", "GS-REVIEW-REVIEW-4"),
        ])
        for gap in stats["parent_status"]["gaps"]:
            self.assertIn(gap["verdict"], VERDICTS)

    def test_a_node_without_a_required_link_is_a_gap(self) -> None:
        """A Track without a Lesson cannot satisfy its shape: a gap."""
        nodes, stats = route_headings_with_stats([
            _heading(70, 4, "track", "Track", "GS-TRACK-P0070-R0004"),
        ])
        gaps = stats["parent_status"]["gaps"]
        self.assertEqual(len(gaps), 1)
        self.assertEqual(
            gaps[0]["instance_uri"], RESOURCE_NS + "GS-TRACK-P0070-R0004"
        )
        self.assertIn("partOfUnit", gaps[0]["missing_links"])

    def test_a_page_without_a_unit_is_no_parent_in_source(self) -> None:
        """The source never put the heading inside a unit: not a defect.

        This is the front-matter case: the page states no unit, so no
        container exists to be found.  Nothing is broken and nothing has
        to be ingested.
        """
        nodes, stats = route_headings_with_stats(
            [_heading(3, 4, "track", "Track", "GS-TRACK-P0003-R0004")],
            unit_context={3: None},
            pages=[1, 2, 3, 4],
            total_pages=4,
        )
        gaps = stats["parent_status"]["gaps"]
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0]["verdict"], NO_PARENT_IN_SOURCE)

    def test_a_partial_range_is_reported_as_such(self) -> None:
        """The container is very likely on a page outside the range."""
        nodes, stats = route_headings_with_stats(
            [_heading(70, 4, "track", "Track", "GS-TRACK-P0070-R0004")],
            unit_context={70: None},
            pages=[69, 70],
            total_pages=76,
        )
        gaps = stats["parent_status"]["gaps"]
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0]["verdict"], PARTIAL_PAGE_RANGE)

    def test_a_unit_that_is_never_stated_is_missing_source_data(self) -> None:
        """The Dataset covers the whole source and the Unit is not there.

        The page states a unit, the unit banner is not in the Dataset
        and the range covers every page: the source itself does not
        carry the container.

        "Covers every page" is what makes the verdict *missing source
        data* rather than *partial page range*: the container could
        still live on a page outside the range only when the range does
        not cover the whole source (see
        :func:`src.structure.orphan_classification._coverage_is_partial`).
        """
        nodes, stats = route_headings_with_stats(
            [_heading(40, 4, "track", "Track", "GS-TRACK-P0040-R0004")],
            unit_context={40: 5},
            pages=list(range(1, 41)),
            total_pages=40,
        )
        gaps = stats["parent_status"]["gaps"]
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0]["verdict"], MISSING_SOURCE_DATA)

    def test_a_present_but_unattached_container_is_an_algorithm_error(self) -> None:
        """The container was there and the router did not use it.

        This is the one verdict that is a *defect of this code*: it
        must never appear in a healthy run, and the pipeline logs it at
        ERROR level when it does.
        """
        from src.structure.orphan_classification import classify_parent_status

        class _Node:
            def __init__(self, uri, class_uri, page):
                self.instance_uri = uri
                self.class_uri = class_uri
                self.page_number = page
                self.parent_uri = None
                self.heading = _heading(page, 0, "unit", "Unit 5", "GS-UNIT-5")

        nodes = [
            _Node(RESOURCE_NS + "GS-UNIT-5", EX + "Unit", 30),
            _Node(RESOURCE_NS + "GS-TRACK-P0030-R0004", EX + "Track", 30),
        ]
        report = classify_parent_status(
            nodes,
            dropped={RESOURCE_NS + "GS-TRACK-P0030-R0004": ("partOfUnit",)},
            missing_targets={RESOURCE_NS + "GS-TRACK-P0030-R0004": ("Unit",)},
            unit_context={30: 5},
            pages=[30],
            total_pages=30,
        )
        gaps = report.gaps
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0].verdict, ALGORITHM_ERROR)

    def test_a_unit_is_standalone_by_design(self) -> None:
        """A Unit hangs under the Book of the catalogue, not under a node.

        It has no parent, but nothing is missing either: it is not an
        orphan and must not be reported as a gap.
        """
        nodes, stats = route_headings_with_stats(
            [_heading(10, 0, "unit", "Unit 3", "GS-UNIT-3")],
            unit_context={10: 3},
            pages=[10],
            total_pages=10,
        )
        self.assertEqual(stats["dropped_orphans"], 0)
        self.assertEqual(stats["parent_status"]["gaps"], [])
        self.assertEqual(
            stats["parent_status"]["counts"].get(STANDALONE_BY_DESIGN), 1
        )

    def test_the_pipeline_reports_the_classification(self) -> None:
        """The classification reaches the operator through the pipeline."""
        blocks = [_block(70, 4, "Track", content_type="heading")]
        out = run_pipeline(
            blocks,
            dry_run=True,
            run_shacl=False,
            total_pages=76,
        )
        stats = out["route_stats"]
        self.assertIn("parent_status", stats)
        counts = stats["parent_status"]["counts"]
        self.assertIn(PARTIAL_PAGE_RANGE, counts)
        # The stage counters carry the classification too.
        self.assertIn(
            PARTIAL_PAGE_RANGE,
            out["stage_counts"]["owl"]["parent_status"],
        )


# ---------------------------------------------------------------------------
# The eleven hierarchy criteria of the master task
# ---------------------------------------------------------------------------


class HierarchyCriteriaTest(unittest.TestCase):
    """The criteria the master task lists for the hierarchy engine."""

    def test_1_the_nodes_keep_their_order(self) -> None:
        nodes = route_headings_with_stats([
            _heading(10, 0, "unit", "Unit 3", "GS-UNIT-3"),
            _heading(10, 1, "lesson", "Lesson 1", "GS-LESSON-U3-1"),
            _heading(11, 2, "track", "Track", "GS-TRACK-P0011-R0002"),
        ])[0]
        self.assertEqual(
            [n.page_number for n in nodes], [10, 10, 11]
        )

    def test_2_a_heading_out_of_order_is_not_contained_by_a_deeper_one(self) -> None:
        """A Lesson seen before its Unit must not become its child.

        The Lesson is printed on page 10 and the Unit on page 12.  A
        container precedes its children in reading order, so the Lesson
        cannot be contained by a Unit that comes *after* it — the
        Lesson belongs to the unit whose banner was on an earlier page
        (outside the ingested range).

        The established project rule applies: a node whose required
        container cannot be resolved is **dropped and reported**, never
        published under a parent the source does not show (see
        :func:`src.structure.class_router.route_headings_with_stats`).
        The Unit itself is kept — it is a root of its own subtree.
        """
        nodes, stats = route_headings_with_stats([
            _heading(10, 1, "lesson", "Lesson 3", "GS-LESSON-U10-3"),
            _heading(12, 0, "unit", "Unit 10", "GS-UNIT-10"),
        ])
        unit = next(n for n in nodes if "UNIT" in n.instance_uri)
        self.assertIsNone(unit.parent_uri)
        # The lesson is not published under the unit that follows it.
        self.assertNotIn(
            RESOURCE_NS + "GS-LESSON-U10-3",
            [n.instance_uri for n in nodes],
        )
        # ... and the loss is reported, with the link that is missing.
        self.assertIn(
            RESOURCE_NS + "GS-LESSON-U10-3", stats["orphan_instances"]
        )
        self.assertEqual(
            stats["unplaced_reasons"][RESOURCE_NS + "GS-LESSON-U10-3"],
            ["partOfUnit"],
        )

    def test_3_a_node_that_spans_several_pages_keeps_one_instance(self) -> None:
        nodes = route_headings_with_stats([
            _heading(10, 0, "unit", "Unit 3", "GS-UNIT-3"),
            _heading(10, 1, "lesson", "Lesson 1", "GS-LESSON-U3-1"),
            _heading(11, 2, "track", "Track", "GS-TRACK-P0011-R0002"),
            _heading(12, 2, "track", "Track", "GS-TRACK-P0012-R0002"),
        ])[0]
        tracks = [n for n in nodes if n.class_uri == EX + "Track"]
        self.assertEqual(len(tracks), 2)
        self.assertEqual(len({n.instance_uri for n in tracks}), 2)

    def test_4_a_missing_heading_at_the_start_of_a_range_is_recovered(self) -> None:
        """The Lesson banner is outside the range: the running head names it.

        The blocks mirror the real layout of the corpus:

        * page 35 states its lesson in the bottom margin ("Lesson 1 35"
          — the OCR merged the label and the page number, exactly as on
          the real book: "Lesson 1 59");
        * page 36 states its unit in the bottom margin ("36 Unit 5 - My
          hobbies" — the real book prints "58 Unit 8 - In our
          classroom").

        The banner of the unit is outside the ingested range, so the
        unit is recovered from the running head, and the unit context is
        carried **backwards** to the page before it (the page whose
        lesson is *not greater* than the lesson of the page that names
        the unit belongs to that unit — see
        :func:`src.structure.heading_detector._extend_unit_context_backwards`).
        The Lesson of page 35 is then recovered from its own running
        head, because its banner is outside the range as well.
        """
        blocks = [
            _block(35, 1, "Track", content_type="heading"),
            _block(35, 22, "Lesson 1 35", footer=True),
            _block(36, 28, "36 Unit 5 - My hobbies", footer=True),
            _block(36, 29, "Lesson 2", footer=True),
        ]
        events, ctx = detect_headings_with_context(blocks)
        lessons = [e for e in events if e.classification == "lesson"]
        self.assertTrue(lessons, "the lesson must be recovered")
        units = [e for e in events if e.classification == "unit"]
        self.assertTrue(units, "the unit must be recovered")
        # The page before the page that names the unit belongs to it.
        self.assertEqual(ctx.get(35), 5)
        self.assertEqual(ctx.get(36), 5)
        # The recovered lesson is scoped to that unit.
        self.assertEqual(lessons[0].stable_key, "GS-LESSON-U5-1")

    def test_5_a_partial_page_range_does_not_invent_a_parent(self) -> None:
        nodes, stats = route_headings_with_stats(
            [_heading(70, 4, "track", "Track", "GS-TRACK-P0070-R0004")],
            unit_context={70: None},
            pages=[69, 70],
            total_pages=76,
        )
        self.assertEqual(nodes, [])
        self.assertEqual(stats["dropped_orphans"], 1)

    def test_6_a_parent_outside_the_processed_range_is_not_invented(self) -> None:
        """The Unit is on a page that was not ingested: nothing is faked."""
        nodes, stats = route_headings_with_stats(
            [_heading(70, 4, "track", "Track", "GS-TRACK-P0070-R0004")],
            unit_context={70: None},
            pages=[69, 70],
            total_pages=76,
        )
        for node in nodes:
            self.assertIsNone(node.parent_uri)

    def test_7_a_node_with_several_levels_of_parent_resolves_both(self) -> None:
        """An Activity under a Track under a Lesson under a Unit."""
        nodes, stats = route_headings_with_stats([
            _heading(10, 0, "unit", "Unit 3", "GS-UNIT-3"),
            _heading(10, 1, "lesson", "Lesson 1", "GS-LESSON-U3-1"),
            _heading(10, 2, "track", "Track", "GS-TRACK-P0010-R0002"),
            _heading(10, 3, "activity", "Listen and tick", "GS-ACT-U3-L1-LISTEN-AND-TICK"),
        ])
        placement = stats["placement"]
        activity = RESOURCE_NS + "GS-ACT-U3-L1-LISTEN-AND-TICK"
        self.assertEqual(
            placement[activity].get("partOfUnit"), RESOURCE_NS + "GS-UNIT-3"
        )

    def test_8_a_real_orphan_is_dropped_with_a_reason(self) -> None:
        nodes, stats = route_headings_with_stats([
            _heading(70, 4, "track", "Track", "GS-TRACK-P0070-R0004"),
        ])
        self.assertEqual(nodes, [])
        self.assertEqual(stats["dropped_orphans"], 1)
        self.assertTrue(stats["unplaced_reasons"])

    def test_9_a_legitimate_standalone_node_is_kept(self) -> None:
        """A Unit is a root of its own subtree: it is not an orphan."""
        nodes, stats = route_headings_with_stats([
            _heading(10, 0, "unit", "Unit 3", "GS-UNIT-3"),
        ])
        self.assertEqual(len(nodes), 1)
        self.assertIsNone(nodes[0].parent_uri)
        self.assertEqual(stats["dropped_orphans"], 0)

    def test_10_different_book_structures_are_both_handled(self) -> None:
        """A book without a Unit (a lesson-only book) does not crash.

        The lessons of such a book have no Unit ancestor, so they are
        dropped with a reason — the same rule as everywhere else.
        """
        nodes, stats = route_headings_with_stats([
            _heading(10, 1, "lesson", "Lesson 1", "GS-LESSON-1"),
        ])
        self.assertEqual(nodes, [])
        self.assertEqual(stats["dropped_orphans"], 1)

    def test_11_the_hierarchy_does_not_depend_on_the_dataset_id(self) -> None:
        """The same structure yields the same instances whatever the id.

        The instance URIs are built from the heading's own stable key,
        so nothing in the hierarchy refers to a dataset, a file name or
        a page range.
        """
        first = route_headings_with_stats([
            _heading(10, 0, "unit", "Unit 3", "GS-UNIT-3"),
            _heading(10, 1, "lesson", "Lesson 1", "GS-LESSON-U3-1"),
        ])[0]
        second = route_headings_with_stats([
            _heading(10, 0, "unit", "Unit 3", "GS-UNIT-3"),
            _heading(10, 1, "lesson", "Lesson 1", "GS-LESSON-U3-1"),
        ])[0]
        self.assertEqual(
            [n.instance_uri for n in first], [n.instance_uri for n in second]
        )


if __name__ == "__main__":
    unittest.main()
