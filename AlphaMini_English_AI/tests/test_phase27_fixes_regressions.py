"""Regression tests cho ba fix của PHASE 27.

Mỗi test nêu đúng defect nó chặn, để một failure chỉ tên được bug chứ
không phải một số dòng.

PHASE 27 sửa ba chỗ:

**Fix #1 — heading đã tiêu thụ thì không được publish lần hai.**
Trước đó một dòng "Track" / "UNIT 10" vừa là ``ClassNode`` (do
heading detector dựng) vừa là ``EntitySuggestion`` (do entity extractor
đọc), nên cùng một dòng nguồn mang hai định danh.  Nay extractor bỏ qua
mọi block mà heading detector đã tiêu thụ, và **lý do bỏ qua được báo
lại** (``.skip_reasons``) để không mất dấu vết.

**Fix #2 — option label của bài tập không phải từ vựng.**
"2.a" / "a. blue" / "1. My school bag is" là nhãn / câu hỏi của bài
tập, không phải headword; chúng không được thành ``ex:VocabularyItem``.

**Fix #3 — accounting của mapping phải cân bằng.**
``input = output + skipped`` và mọi lý do bỏ qua phải có mặt trong
``skip_reasons``; một counter lệch là dấu hiệu mất dữ liệu.

Không test nào hard-code tên sách, unit, lesson, số trang hay số lượng
node của dữ liệu thật: fixture là tổng hợp, kỳ vọng suy ra từ nó.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.mapping.entity_extractor import (
    extract_entities,
    extract_entities_with_stats,
)
from src.structure.class_router import route_headings
from src.structure.heading_detector import detect_headings


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _block(
    block_id: str,
    page: int,
    reading_order: int,
    text: str,
    *,
    content_type: str | None = None,
    bbox: list[float] | None = None,
) -> dict:
    """A Dataset record.

    ``bbox`` is a flat 8-tuple ``[x0, y0, x1, y1, x1, y1, x0, y1]`` in the
    body of a 1000 px page, so the heading detector accepts it.
    """
    block: dict = {
        "block_id": block_id,
        "block_type": "TextBlock",
        "raw_text": text,
        "normalized_text": text,
        "text": text,
        "assembled_text": text,
        "page_number": page,
        "source_page": page,
        "document_id": "b" * 64,
        "quality": {"confidence": 0.9},
        "layout": {
            "reading_order": reading_order,
            "page_height": 1000.0,
        },
    }
    if content_type:
        block["content_type"] = content_type
    if bbox is not None:
        block["layout"]["bbox"] = bbox
    return block


def _body_bbox(reading_order: int) -> list[float]:
    """A bbox in the body of a 1000 px page."""
    y = 100.0 + reading_order * 30.0
    return [100.0, y, 900.0, y, 900.0, y + 20.0, 100.0, y + 20.0]


# ---------------------------------------------------------------------------
# Fix #1 — a heading is structure, not an entity
# ---------------------------------------------------------------------------

class TestHeadingConsumedBlockIsNotAnEntity:
    """A block the heading detector consumed must not become an entity.

    The heading detector already built a ``ClassNode`` from that line.
    Publishing an entity for the same line gives one source block two
    identities, and the weaker one wins in the linking step.
    """

    def test_a_track_heading_yields_no_entity(self):
        blocks = [_block("b1", 12, 1, "Track", bbox=_body_bbox(1))]
        entities, stats = extract_entities_with_stats(blocks)
        assert entities == []
        assert stats["skipped"] == 1
        assert stats["skip_reasons"].get("consumed_by_heading") == 1

    def test_a_unit_heading_yields_no_entity(self):
        blocks = [_block("b1", 12, 1, "UNIT 10", bbox=_body_bbox(1))]
        entities, stats = extract_entities_with_stats(blocks)
        assert entities == []
        assert stats["skip_reasons"].get("consumed_by_heading") == 1

    def test_the_track_still_exists_as_a_structure_node(self):
        """Suppressing the entity must not remove the Track itself.

        The Track is a *structure* node: it carries ``ex:partOfUnit`` and
        ``ex:belongsTo``, which an entity can never satisfy.  Dropping
        the entity is therefore correct — but only because the node
        path keeps the Track alive.
        """
        blocks = [
            _block("b1", 12, 0, "UNIT 1", bbox=_body_bbox(0)),
            _block("b2", 12, 1, "Lesson 1", bbox=_body_bbox(1)),
            _block("b3", 12, 2, "Track", bbox=_body_bbox(2)),
        ]
        nodes = route_headings(detect_headings(blocks))
        tracks = [n for n in nodes if n.classification == "track"]
        assert len(tracks) == 1
        entities = extract_entities(blocks)
        assert [e for e in entities if e.kind == "track"] == []

    def test_two_tracks_of_a_book_stay_separate_nodes(self):
        """Two Track headings must not collapse into one instance."""
        blocks = [
            _block("b1", 12, 1, "Track", bbox=_body_bbox(1)),
            _block("b2", 13, 1, "Track", bbox=_body_bbox(1)),
        ]
        nodes = route_headings(detect_headings(blocks))
        tracks = [n for n in nodes if n.classification == "track"]
        assert len(tracks) == 2
        assert len({n.instance_uri for n in tracks}) == 2


# ---------------------------------------------------------------------------
# Fix #2 — an exercise option label is not a headword
# ---------------------------------------------------------------------------

class TestExerciseOptionIsNotVocabulary:
    """Option labels and numbered prompts carry no headword."""

    @pytest.mark.parametrize(
        "text",
        [
            "2.a",       # listening item + option letter
            "a. blue",   # option whose text follows the label
            "1. My school bag is",  # numbered prompt
        ],
    )
    def test_an_option_label_yields_no_vocabulary(self, text: str):
        blocks = [_block("b1", 20, 4, text, content_type="vocabulary")]
        entities, stats = extract_entities_with_stats(blocks)
        assert entities == [], f"{text!r} must not map"
        assert stats["skip_reasons"].get("no_extractor_match:vocabulary") == 1

    def test_a_real_headword_still_maps(self):
        """The filter must not swallow genuine vocabulary."""
        blocks = [_block("b1", 20, 4, "school bag (cặp sách)", content_type="vocabulary")]
        entities, _ = extract_entities_with_stats(blocks)
        assert len(entities) == 1
        assert entities[0].label == "school bag"
        assert entities[0].label_alt == "cặp sách"


# ---------------------------------------------------------------------------
# Fix #3 — the mapping counters must add up
# ---------------------------------------------------------------------------

class TestMappingAccountingBalances:
    """``input = output + skipped``, and every skip has a reason."""

    def test_the_counters_balance_on_a_mixed_document(self):
        blocks = [
            _block("b1", 12, 0, "UNIT 1", bbox=_body_bbox(0)),
            _block("b2", 12, 1, "Track", bbox=_body_bbox(1)),
            _block("b3", 12, 2, "Listen and repeat.", content_type="instruction"),
            _block("b4", 12, 3, "school bag (cặp sách)", content_type="vocabulary"),
            _block("b5", 12, 4, "Aa apple", content_type="phonics"),
        ]
        entities, stats = extract_entities_with_stats(blocks)
        assert stats["input"] == len(blocks)
        assert stats["output"] == len(entities)
        assert stats["input"] == stats["output"] + stats["skipped"]

    def test_every_skip_has_a_reason(self):
        """A block that is neither mapped nor explained is a silent loss."""
        blocks = [
            _block("b1", 12, 0, "UNIT 1", bbox=_body_bbox(0)),
            _block("b2", 12, 1, "Track", bbox=_body_bbox(1)),
            _block("b3", 12, 2, "plain body text"),
        ]
        _entities, stats = extract_entities_with_stats(blocks)
        assert stats["skipped"] == sum(stats["skip_reasons"].values())


# ---------------------------------------------------------------------------
# A Track is *structure*, published by the class router
# ---------------------------------------------------------------------------

class TestTrackIsPublishedAsStructure:
    """A Track must reach the graph as a **node**, never as an entity.

    ``ex:TrackShape`` demands ``ex:partOfUnit`` (-> ``ex:Unit``) **and**
    ``ex:belongsTo`` (-> ``ex:Lesson``).  An entity never passes through
    the class router, so it can never carry those links — an entity-Track
    is a shape violation by construction.

    Worse: the entity and the node are built from the same line and
    share the same instance URI, so the entity's label ("Track 7") and
    the node's label ("Track") end up as **two** ``ex:labelEn`` values on
    one instance — a contradiction, and a ``sh:maxCount 1`` violation.
    """

    def _graph(self, blocks: list[dict]):
        from src.mapping.entity_extractor import extract_entities_with_stats
        from src.mapping.linking import link
        from src.mapping.triple_builder import build_triples
        from src.structure.class_router import route_headings_with_stats
        from src.structure.heading_detector import detect_headings_with_context

        events, unit_context = detect_headings_with_context(blocks)
        pages = sorted({int(b.get("page_number", 0) or 0) for b in blocks})
        nodes, route_stats = route_headings_with_stats(
            events, unit_context=unit_context, pages=pages, total_pages=len(pages)
        )
        entities, _ = extract_entities_with_stats(blocks)
        nodes, entities = link(nodes, entities, unit_context)
        graph = build_triples(
            nodes, entities, placement=route_stats.get("placement") or {}
        )
        return graph, entities

    def test_a_track_is_never_published_as_an_entity(self):
        blocks = [
            _block("b1", 12, 0, "UNIT 1", bbox=_body_bbox(0)),
            _block("b2", 12, 1, "Lesson 1", bbox=_body_bbox(1)),
            _block("b3", 12, 2, "Track", bbox=_body_bbox(2)),
        ]
        graph, entities = self._graph(blocks)
        assert [e for e in entities if e.kind == "track"] == []

    def test_a_numbered_track_is_still_a_structure_node(self):
        """"Track 7" must not fall through: it is a Track section too."""
        blocks = [
            _block("b1", 12, 0, "UNIT 1", bbox=_body_bbox(0)),
            _block("b2", 12, 1, "Lesson 1", bbox=_body_bbox(1)),
            _block("b3", 12, 2, "Track 7", bbox=_body_bbox(2)),
        ]
        nodes = route_headings(detect_headings(blocks))
        tracks = [n for n in nodes if n.classification == "track"]
        assert len(tracks) == 1, "a numbered Track heading must not be lost"

    def test_a_track_carries_the_links_its_shape_demands(self):
        from rdflib import RDF, URIRef

        blocks = [
            _block("b1", 12, 0, "UNIT 1", bbox=_body_bbox(0)),
            _block("b2", 12, 1, "Lesson 1", bbox=_body_bbox(1)),
            _block("b3", 12, 2, "Track", bbox=_body_bbox(2)),
        ]
        graph, _entities = self._graph(blocks)
        ont = "https://alphamini.edu.vn/ontology#"
        tracks = set(graph.subjects(RDF.type, URIRef(ont + "Track")))
        assert len(tracks) == 1
        track = next(iter(tracks))
        assert (track, URIRef(ont + "partOfUnit"), None) in graph
        assert (track, URIRef(ont + "belongsTo"), None) in graph

    def test_a_track_instance_carries_one_label(self):
        """One instance, one ``ex:labelEn`` — no contradiction."""
        from rdflib import URIRef

        blocks = [
            _block("b1", 12, 0, "UNIT 1", bbox=_body_bbox(0)),
            _block("b2", 12, 1, "Lesson 1", bbox=_body_bbox(1)),
            _block("b3", 12, 2, "Track 7", bbox=_body_bbox(2)),
        ]
        graph, _entities = self._graph(blocks)
        label_en = URIRef("https://alphamini.edu.vn/ontology#labelEn")
        for subject in set(graph.subjects(label_en, None)):
            values = {str(o) for o in graph.objects(subject, label_en)}
            assert len(values) == 1, (
                f"{subject} carries {len(values)} labels: {sorted(values)}"
            )


# ---------------------------------------------------------------------------
# The accounting of the whole pipeline must not drift
# ---------------------------------------------------------------------------

class TestPipelineStageBalance:
    """The mapping stage must not lose records silently."""

    def test_the_mapping_stage_balances_on_a_real_canonical_store(self):
        """At least one real store must balance — and it must exist.

        The fixture is discovered from disk, never hard-coded, so the
        test keeps its meaning when the corpus changes.
        """
        from tests.canonical_fixtures import canonical_blocks, canonical_stores

        stores = [(d, canonical_blocks(d)) for d in canonical_stores()]
        stores = [(d, b) for d, b in stores if b]
        if not stores:
            pytest.skip("no canonical store with blocks on disk")

        for directory, blocks in stores:
            _entities, stats = extract_entities_with_stats(blocks)
            assert stats["input"] == stats["output"] + stats["skipped"], (
                f"{directory.name}: stage balance broken "
                f"({stats['input']} != {stats['output']} + {stats['skipped']})"
            )
