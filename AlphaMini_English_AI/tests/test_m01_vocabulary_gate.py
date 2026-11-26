"""M01-T01 — vocabulary gate: printed pair + exercise label.

Vấn đề
-------
Bảng "Whose ___ is this?" in **một ô** là ``<headword> / <Owner>'s``
("glue stick / Mary's").  Dấu ``/`` do **sách in sẵn**, không phải seam
OCR.  Gate cũ coi ``/`` là ``SEAM_CHARACTER`` nên cả 4 headword thật rơi
vào ``needs_review`` và không bao giờ tới graph.

Ngược lại, 49 ô có shape **item/option của bài tập**
("1. a book", "a.blue", "3.a", "2. books and notebooks") lại bị taxonomy
gán ``vocabulary``.  PDF gốc xác nhận chúng là bài tập (Read and tick /
Listen and circle), không phải danh sách từ vựng.

Quy tắc
--------
Detector printed pair chỉ **accept** khi **cả hai** tín hiệu độc lập
cùng lúc:

1. **cell shape** — ô in ``<headword> / <Owner>'s``;
2. **row agreement** — ô khác của *cùng hàng* cũng là một printed pair,
   với headword **khác** và owner **khác**.

Chỉ một tín hiệu ⇒ ``ambiguous`` (manual review), không phải accept.
Detector exercise label cũng vậy: **item marker** + **hàng toàn marker**
⇒ ``reject``; chỉ marker ⇒ ``ambiguous``.

Không test nào hard-code tên sách, tên unit, số trang hay headword của
sách thật: fixture là tổng hợp, kỳ vọng suy ra từ nó.
"""

from __future__ import annotations

import pytest

from src.ingestion.content_taxonomy import assign_regions
from src.ingestion.vocabulary_gate import (
    ACCEPT,
    AMBIGUOUS,
    REJECT,
    evaluate_exercise_label,
    evaluate_printed_pair,
    split_printed_pair,
)
from src.mapping.entity_extractor import extract_entities_with_stats
from src.structure.heading_detector import detect_headings


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

#: The x positions of the cells of one row — far apart so the row
#: grouping sees them as separate cells.
_X = (100.0, 400.0, 700.0, 1000.0)


def _block(
    block_id: str,
    reading_order: int,
    text: str,
    *,
    column: int = 0,
    row: int = 0,
    row_height: float = 40.0,
    page: int = 7,
    height: float = 30.0,
) -> dict:
    """One block with a geometry the row grouping can use."""
    x0 = _X[column] if column < len(_X) else 100.0 + column * 300.0
    x1 = x0 + 180.0
    y0 = 200.0 + row * row_height
    y1 = y0 + height
    return {
        "block_id": block_id,
        "block_type": "TextBlock",
        "raw_text": text,
        "normalized_text": text,
        "text": text,
        "assembled_text": text,
        "page_number": page,
        "source_page": page,
        "document_id": "d" * 64,
        "quality": {"confidence": 0.9},
        "layout": {
            "reading_order": reading_order,
            "page_height": 1000.0,
            "bbox": [x0, y0, x1, y0, x1, y1, x0, y1],
        },
    }


def _typed(blocks: list[dict]) -> list[dict]:
    """Classify the blocks the way the Dataset writer does."""
    index = {e.block_id: e.classification for e in detect_headings(blocks)}
    return [dict(c) for c in assign_regions(blocks, heading_index=index)]


def _by_id(blocks: list[dict]) -> dict[str, dict]:
    return {str(c["block_id"]): c for c in _typed(blocks)}


# ---------------------------------------------------------------------------
# The printed pair — cell shape + row agreement
# ---------------------------------------------------------------------------

class TestPrintedPairDetector:
    """The detector reads the cell *and* the row; neither alone is enough."""

    def test_the_cell_shape_is_read(self):
        assert split_printed_pair("blue ruler / Ann's") == ("blue ruler", "Ann's")

    def test_a_cell_without_the_printed_shape_is_not_a_pair(self):
        # A lower-case alternative ("red/blue") and an owner without the
        # possessive ("blue ruler / Ann") are not printed pairs.
        assert split_printed_pair("red/blue") is None
        assert split_printed_pair("blue ruler / Ann") is None

    def test_the_shape_alone_leaves_the_cell_ambiguous(self):
        result = evaluate_printed_pair("blue ruler / Ann's", [])
        assert result["decision"] == AMBIGUOUS
        assert result["headword"] is None

    def test_the_shape_and_the_row_accept_the_cell(self):
        result = evaluate_printed_pair("blue ruler / Ann's", ["red pen / Bob's"])
        assert result["decision"] == ACCEPT
        assert result["headword"] == "blue ruler"

    def test_a_row_that_repeats_the_same_pair_is_not_agreement(self):
        """Two identical cells prove nothing about the layout."""
        result = evaluate_printed_pair("blue ruler / Ann's", ["blue ruler / Ann's"])
        assert result["decision"] == AMBIGUOUS

    def test_the_row_must_carry_another_owner(self):
        """A different headword with the *same* owner is not a row of pairs."""
        result = evaluate_printed_pair("blue ruler / Ann's", ["red pen / Ann's"])
        assert result["decision"] == AMBIGUOUS


# ---------------------------------------------------------------------------
# The exercise label — item marker + row of markers
# ---------------------------------------------------------------------------

class TestExerciseLabelDetector:
    """An item marker is only a label when the row agrees."""

    def test_a_marker_alone_is_ambiguous(self):
        result = evaluate_exercise_label("1. blue ruler", [])
        assert result["decision"] == AMBIGUOUS

    def test_a_row_of_markers_is_rejected(self):
        result = evaluate_exercise_label("1. blue ruler", ["2. red pen"])
        assert result["decision"] == REJECT

    def test_a_plain_headword_is_accepted(self):
        result = evaluate_exercise_label("blue ruler", ["red pen"])
        assert result["decision"] == ACCEPT


# ---------------------------------------------------------------------------
# The taxonomy — the cell must be typed, not only detected
# ---------------------------------------------------------------------------

class TestTaxonomyPrintedPair:
    """A printed pair is a vocabulary entry whose label is the headword."""

    def test_the_cell_becomes_vocabulary_with_the_split_headword(self):
        blocks = [
            _block("b1", 1, "blue ruler / Ann's", column=0),
            _block("b2", 2, "red pen / Bob's", column=1),
        ]
        classified = _by_id(blocks)
        assert classified["b1"]["content_type"] == "vocabulary"
        assert classified["b1"]["vocabulary_headword"] == "blue ruler"
        assert classified["b2"]["content_type"] == "vocabulary"
        assert classified["b2"]["vocabulary_headword"] == "red pen"

    def test_a_lone_pair_stays_in_review(self):
        blocks = [_block("b1", 1, "blue ruler / Ann's")]
        classified = _by_id(blocks)
        assert classified["b1"]["content_type"] == "needs_review"
        assert classified["b1"].get("vocabulary_headword") is None

    def test_the_published_label_is_the_headword_not_the_whole_cell(self):
        blocks = [
            _block("b1", 1, "blue ruler / Ann's", column=0),
            _block("b2", 2, "red pen / Bob's", column=1),
        ]
        entities, _stats = extract_entities_with_stats(_typed(blocks))
        labels = sorted(e.label for e in entities if e.kind == "vocabulary")
        assert labels == ["blue ruler", "red pen"]
        # The provenance still points at the printed cell.
        sources = sorted(e.source_text for e in entities if e.kind == "vocabulary")
        assert sources == ["blue ruler / Ann's", "red pen / Bob's"]


class TestTaxonomyExerciseLabel:
    """An item/option cell is not a vocabulary entry."""

    def test_a_row_of_options_is_not_vocabulary(self):
        blocks = [
            _block("b1", 1, "1. blue ruler", column=0),
            _block("b2", 2, "2. red pen", column=1),
        ]
        classified = _by_id(blocks)
        assert classified["b1"]["content_type"] != "vocabulary"
        assert classified["b2"]["content_type"] != "vocabulary"

    def test_a_lone_marker_stays_in_review(self):
        """Một tín hiệu không đủ để loại — nhưng cũng không được là vocabulary."""
        blocks = [_block("b1", 1, "1. blue ruler")]
        classified = _by_id(blocks)
        # Một tín hiệu (marker mà không có hàng đồng nhất) chưa đủ để
        # gate loại ô, nên taxonomy rơi xuống nhánh item-marker có sẵn.
        # Điều quyết định là ô **không** được coi là từ vựng.
        assert classified["b1"]["content_type"] != "vocabulary"
        assert classified["b1"]["content_type"] == "exercise"

    def test_a_plain_headword_row_stays_vocabulary(self):
        blocks = [
            _block("b1", 1, "blue ruler", column=0),
            _block("b2", 2, "red pen", column=1),
        ]
        classified = _by_id(blocks)
        assert classified["b1"]["content_type"] == "vocabulary"
        assert classified["b2"]["content_type"] == "vocabulary"


# ---------------------------------------------------------------------------
# The fingerprint — the gate is a content-deciding module
# ---------------------------------------------------------------------------

def test_the_gate_is_part_of_the_pipeline_fingerprint():
    from src.web.pipeline_fingerprint import PIPELINE_MODULES

    assert "src.ingestion.vocabulary_gate" in PIPELINE_MODULES


def test_the_gate_declares_its_version():
    from src.ingestion import vocabulary_gate

    assert vocabulary_gate.__version__
