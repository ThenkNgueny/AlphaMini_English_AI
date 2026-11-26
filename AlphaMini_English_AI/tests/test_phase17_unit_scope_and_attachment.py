"""PHASE 17 — Unit scope, lesson recovery and entity attachment.

Ba defect thật được chốt ở đây, mỗi cái có một regression test riêng:

H1 — **Lesson không có banner bị mất**
    Trang đầu của một Lesson ("LESSON 1") nằm ngoài page range đã
    ingest.  Các trang sau chỉ lặp lại số bài ở running head
    ("Lesson 1" + số trang).  Trước đây detector bỏ qua mọi block ở
    footer ⇒ Lesson không có node ⇒ các heading của trang đó không
    có container ⇒ bị drop ⇒ **nội dung học liệu mất**.

H2 — **node Unit đặt sai trang**
    Unit chỉ được biết qua running head ("36 Unit 5 - My hobbies"),
    nên node phải đặt ở **trang đầu tiên của Unit** — trang mà
    Unit chứa.  Trước đây node đặt ở trang đầu tiên *có* running head,
    nên Unit 5 mất trang 35 (trang bắt đầu "Listen and number.").

H3 — **entity gắn sang Unit khác**
    Entity được attach vào node cấu trúc **gần nhất đọc trước**,
    kể cả node ở trang trước và thuộc Unit khác.  Từ "black",
    "blue", "brown", "orange" (trang 67, Unit 8) bị gắn vào Track ở
    trang 40 (Unit 5) ⇒ graph nói từ vựng của Unit 8 thuộc Unit 5.

Test dùng block giả lập bám sát dữ liệu thật (footer ở rìa dưới
trang, running head ghi "Lesson N" + số trang), không hard-code ID sách
cụ thể.
"""
from __future__ import annotations

import unittest

from src.mapping.linking import link
from src.structure.class_router import route_headings_with_stats
from src.structure.heading_detector import (
    detect_headings,
    detect_headings_with_context,
)

PAGE_HEIGHT = 1000.0
FOOTER_Y = 950.0
BODY_Y = 100.0


def _block(
    page: int,
    ro: int,
    text: str,
    *,
    footer: bool = False,
    content_type: str = "other",
    confidence: float = 0.95,
) -> dict:
    """One block of a textbook page.

    A footer block sits in the bottom margin (the running head band), a
    body block in the upper part of the page.  The bbox is the polygon
    the OCR backend writes: eight coordinates, not a rectangle.
    """
    y = FOOTER_Y if footer else BODY_Y + ro * 10.0
    x0, x1 = 50.0, 550.0
    bbox = [x0, y, x1, y, x1, y + 20.0, x0, y + 20.0]
    return {
        "block_id": f"p{page:04d}-r{ro:03d}",
        "page_number": page,
        "layout": {
            "reading_order": ro,
            "bbox": bbox,
            "coordinate_space": "cleaned_image_pixel",
            "page_height": PAGE_HEIGHT,
        },
        "normalized_text": text,
        "raw_text": text,
        "content_type": content_type,
        "quality": {"confidence": confidence},
    }


def _unit5_pages() -> list[dict]:
    """The Unit 5 page range: 35 (Lesson 1, banner outside), 36, 37.

    Page 35 states the lesson only in its running head ("Lesson 1" + the
    page number); page 36 carries the "36 Unit 5 - My hobbies" running
    head and the "LESSON 2" banner.
    """
    return [
        # --- page 35: the first page of Unit 5 / Lesson 1 -------------
        _block(35, 1, "Listen and number.", content_type="instruction"),
        _block(35, 2, "Track", content_type="heading"),
        _block(35, 3, "black", content_type="vocabulary"),
        _block(35, 22, "Lesson 1", footer=True),
        _block(35, 23, "35", footer=True),
        # --- page 36: the running head names the unit --------------------
        _block(36, 1, "LESSON 2", content_type="heading"),
        _block(36, 2, "Track", content_type="heading"),
        _block(36, 3, "painting", content_type="vocabulary"),
        _block(36, 28, "36 Unit 5 - My hobbies", footer=True),
    ]


class LessonRecoveredFromRunningHeadTest(unittest.TestCase):
    """H1 — a lesson named only by the running head must not be lost."""

    def test_the_lesson_of_the_first_page_is_recovered(self) -> None:
        events = detect_headings(_unit5_pages())
        lessons = [e for e in events if e.classification == "lesson"]
        self.assertTrue(
            lessons,
            "the running head 'Lesson 1' must produce a Lesson node",
        )
        numbers = {e.canonical_label_en for e in lessons}
        self.assertIn("Lesson 1", numbers)
        self.assertIn("Lesson 2", numbers)

    def test_the_lesson_of_page_35_scopes_to_its_unit(self) -> None:
        events = detect_headings(_unit5_pages())
        by_page = {
            e.page_number: e for e in events if e.classification == "lesson"
        }
        self.assertIn(35, by_page)
        self.assertEqual(by_page[35].stable_key, "GS-LESSON-U5-1")

    def test_the_headings_of_page_35_keep_their_container(self) -> None:
        """A Track without a container cannot satisfy its SHACL shape."""
        events = detect_headings(_unit5_pages())
        nodes, stats = route_headings_with_stats(events)
        self.assertEqual(
            stats.get("dropped_orphans", 0),
            0,
            "no heading may be dropped when the running head names the unit "
            f"and the lesson: {stats.get('orphan_instances')}",
        )
        tracks = [n for n in nodes if n.class_uri.endswith("Track")]
        self.assertTrue(tracks)
        self.assertTrue(all(n.parent_uri for n in tracks))


class UnitNodePlacedAtTheFirstPageTest(unittest.TestCase):
    """H2 — the Unit node belongs to the first page of the unit."""

    def test_the_unit_node_sits_on_the_first_page_of_the_unit(self) -> None:
        events = detect_headings(_unit5_pages())
        units = [e for e in events if e.classification == "unit"]
        self.assertEqual(len(units), 1, "one node per unit")
        self.assertEqual(
            units[0].page_number,
            35,
            "the unit contains the content of page 35, so its node must "
            "be placed there",
        )

    def test_the_unit_context_covers_the_whole_unit(self) -> None:
        _events, context = detect_headings_with_context(_unit5_pages())
        self.assertEqual(context.get(35), 5)
        self.assertEqual(context.get(36), 5)


class EntityStaysInsideItsUnitTest(unittest.TestCase):
    """H3 — an entity may not be attached to a node of another unit."""

    def _two_units(self) -> list[dict]:
        blocks: list[dict] = []
        # Unit 5 — page 40 is the last page of the unit in this range.
        blocks += [
            _block(40, 1, "Review 1", content_type="heading"),
            _block(40, 2, "Track", content_type="heading"),
            _block(40, 30, "40 Unit 5 - My hobbies", footer=True),
        ]
        # Unit 8 — page 67 states the unit only in its running head.
        blocks += [
            _block(67, 1, "Read and tick.", content_type="instruction"),
            _block(67, 2, "black", content_type="vocabulary"),
            _block(67, 3, "blue", content_type="vocabulary"),
            _block(67, 22, "Lesson 3", footer=True),
            _block(67, 23, "67", footer=True),
            _block(68, 1, "UNIT 8", content_type="heading"),
            _block(68, 2, "Track", content_type="heading"),
            _block(68, 3, "red", content_type="vocabulary"),
            _block(68, 30, "68 Unit 8 - My school things", footer=True),
        ]
        return blocks

    def test_a_word_of_one_unit_is_not_attached_to_another_unit(self) -> None:
        from src.mapping.entity_extractor import extract_entities_with_stats

        blocks = self._two_units()
        events, context = detect_headings_with_context(blocks)
        nodes, _stats = route_headings_with_stats(events)
        entities, _ = extract_entities_with_stats(blocks)
        _nodes, linked = link(nodes, entities, context)

        by_uri = {n.instance_uri: n for n in nodes}
        for ent in linked:
            if not ent.related_node_uri:
                continue
            target = by_uri.get(ent.related_node_uri)
            self.assertIsNotNone(
                target,
                f"entity {ent.label!r} points at a node that is not in "
                "the graph",
            )
            # The target's unit must be the unit of the entity's own page.
            target_unit = _unit_number_of_target(target, by_uri, context)
            page_unit = context.get(ent.page_number)
            if page_unit is None:
                continue
            self.assertEqual(
                target_unit,
                page_unit,
                f"entity {ent.label!r} (page {ent.page_number}) is attached "
                f"to a node of another unit",
            )

    def test_the_words_of_the_later_unit_keep_their_own_container(self) -> None:
        from src.mapping.entity_extractor import extract_entities_with_stats

        blocks = self._two_units()
        events, context = detect_headings_with_context(blocks)
        nodes, _stats = route_headings_with_stats(events)
        entities, _ = extract_entities_with_stats(blocks)
        _nodes, linked = link(nodes, entities, context)

        by_label = {e.label: e for e in linked}
        self.assertIn("black", by_label)
        self.assertIsNone(
            by_label["black"].related_node_uri,
            "a word of a unit whose page has no heading of its own must not "
            "borrow the container of another unit",
        )


def _nearest_unit(node, by_uri):
    current = node
    seen = set()
    while current is not None:
        uri = current.instance_uri
        if uri in seen:
            return None
        seen.add(uri)
        if current.class_uri.endswith("Unit"):
            return uri
        parent = current.parent_uri
        current = by_uri.get(parent) if parent else None
    return None


def _unit_number_of_target(node, by_uri, context):
    """The unit *number* of the Unit ancestor of ``node``."""
    unit_uri = _nearest_unit(node, by_uri)
    if unit_uri is None:
        return None
    unit_node = by_uri.get(unit_uri)
    if unit_node is None:
        return None
    return context.get(unit_node.page_number)


if __name__ == "__main__":
    unittest.main()
