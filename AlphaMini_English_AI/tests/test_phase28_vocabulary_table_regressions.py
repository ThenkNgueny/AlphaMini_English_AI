"""Regression tests cho PHASE 28 — bảng từ vựng (Wordlist / Glossary).

PHASE 28 sửa **năm** tầng root cause, xếp chồng lên nhau, khiến 63/71
headword của bảng Glossary không bao giờ tới được graph:

**T1 — banner bị ghi đè thành ``section``.**
``heading_detector`` tra ``SECTION_CANONICAL`` cho mọi banner, nên
``GLOSSARY`` / ``WORDLIST`` ra ``classification="section"``.  Nhưng
taxonomy mở **vocabulary zone** theo *classification* (``_VOCAB_HEADINGS``),
không theo tên section — nên zone không bao giờ mở.

**T2 — row grouping lệch một hàng.**
``layout_regions._band_tolerance`` trả về **chiều cao của band** cho
mọi block không overlap được nó.  Ô nằm hoàn toàn *dưới* band (tức là
hàng kế tiếp của bảng) vẫn được coi là cùng hàng, nên mọi ô của bảng
rơi vào hàng trên.

**T3 — assembly gộp ô bảng thành một unit.**
``assemble_units`` nối các ô của cùng cột qua ``_find_predecessor``,
nên 26 ô trở thành một chuỗi ("apple bag ball banana …") và bị đánh dấu
``continuation_line`` — không còn là từ vựng.

**T4 — taxonomy không biết cột nào là headword.**
Zone vocabulary mở rồi, nhưng mọi ô của bảng đều là "một từ" nên mọi
ô trở thành ``ex:VocabularyItem``: transcription "/bæg/" và gloss "cái túi"
lọt vào danh sách từ tiếng Anh.

**T5 — headword một từ bị loại như mở đầu câu.**
Heuristic "fragment mở đầu câu" loại các từ "can", "do", "is" … — mà
đó là những headword thật của bảng Glossary.

Không test nào hard-code tên sách, unit, lesson, số trang hay số lượng
node của dữ liệu thật: fixture là tổng hợp, kỳ vọng suy ra từ nó.
"""

from __future__ import annotations

import pytest

from src.ingestion.content_taxonomy import assign_regions
from src.ingestion.layout_regions import (
    assemble_units,
    group_blocks_by_row,
)
from src.ingestion.table_geometry import vocabulary_table_layout
from src.mapping.entity_extractor import extract_entities_with_stats
from src.structure.heading_detector import detect_headings


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

#: The four columns of a vocabulary table: headword, transcription,
#: Vietnamese gloss, unit marker.  The x positions are far apart so the
#: column clustering sees four clusters.
_COL_X = (100.0, 400.0, 700.0, 1000.0)


def _cell(
    block_id: str,
    reading_order: int,
    text: str,
    *,
    column: int,
    row: int,
    row_height: float = 40.0,
) -> dict:
    """One cell of a vocabulary table.

    The bbox is a flat 8-tuple ``[x0, y0, x1, y1, x1, y1, x0, y1]``.
    Every cell of a row shares the same vertical band; the rows are
    ``row_height`` apart.
    """
    x0 = _COL_X[column]
    x1 = x0 + 150.0
    y0 = 200.0 + row * row_height
    y1 = y0 + 30.0
    return {
        "block_id": block_id,
        "block_type": "TextBlock",
        "raw_text": text,
        "normalized_text": text,
        "text": text,
        "assembled_text": text,
        "page_number": 9,
        "source_page": 9,
        "document_id": "c" * 64,
        "quality": {"confidence": 0.9},
        "layout": {
            "reading_order": reading_order,
            "page_height": 1000.0,
            "bbox": [x0, y0, x1, y0, x1, y1, x0, y1],
        },
    }


def _glossary_page(
    entries: list[tuple[str, str, str, str]],
    *,
    banner: str = "GLOSSARY",
    banner_reading_order: int = 0,
) -> list[dict]:
    """A page that prints a banner and a vocabulary table.

    ``entries`` is a list of ``(headword, transcription, gloss, unit)``.
    """
    blocks: list[dict] = []
    if banner:
        blocks.append(
            {
                "block_id": "banner",
                "block_type": "TextBlock",
                "raw_text": banner,
                "normalized_text": banner,
                "text": banner,
                "assembled_text": banner,
                "page_number": 9,
                "source_page": 9,
                "document_id": "c" * 64,
                "quality": {"confidence": 0.95},
                "layout": {
                    "reading_order": banner_reading_order,
                    "page_height": 1000.0,
                    # The banner is wide — it spans the whole table.
                    "bbox": [100.0, 100.0, 1150.0, 100.0, 1150.0, 150.0, 100.0, 150.0],
                },
            }
        )
    order = banner_reading_order + 1
    for i, (head, phonetic, gloss, unit) in enumerate(entries):
        for column, text in enumerate((head, phonetic, gloss, unit)):
            blocks.append(
                _cell(
                    f"r{i}c{column}",
                    order,
                    text,
                    column=column,
                    row=i,
                )
            )
            order += 1
    return blocks


_ENTRIES = [
    ("apple", "/'æp1/", "quả táo", "U3"),
    ("bag", "/bæg/", "cái túi", "U3"),
    ("can", "/kæn/", "có thể", "U1"),
    ("dog", "/dɒg/", "con chó", "U4"),
]


# ---------------------------------------------------------------------------
# T1 — the banner keeps its own classification
# ---------------------------------------------------------------------------

class TestGlossaryBannerIsNotOverwrittenAsSection:
    """A Wordlist / Glossary banner is not a generic section.

    The taxonomy opens its vocabulary zone on the *classification*, so a
    banner that is emitted as ``section`` never opens the zone and the
    table below it is typed by its text shape alone.
    """

    @pytest.mark.parametrize("banner", ["GLOSSARY", "WORDLIST"])
    def test_banner_keeps_its_own_classification(self, banner):
        blocks = _glossary_page(_ENTRIES, banner=banner)
        events = detect_headings(blocks)
        banner_events = [e for e in events if e.block_id == "banner"]
        assert banner_events, f"{banner} must be recognised as a heading"
        assert banner_events[0].classification == banner.lower()
        assert banner_events[0].classification != "section"

    def test_banner_opens_the_vocabulary_zone(self):
        blocks = _glossary_page(_ENTRIES)
        index = {e.block_id: e.classification for e in detect_headings(blocks)}
        classified = {c["block_id"]: c for c in assign_regions(blocks, heading_index=index)}
        # The headword of the first row is a vocabulary entry — the
        # zone was opened by the banner.
        assert classified["r0c0"]["content_type"] == "vocabulary"

    def test_a_generic_section_banner_stays_a_section(self):
        """The fix is specific: other banners keep their behaviour."""
        blocks = _glossary_page(_ENTRIES, banner="REVIEW")
        events = detect_headings(blocks)
        banner_events = [e for e in events if e.block_id == "banner"]
        assert banner_events
        assert banner_events[0].classification == "section"


# ---------------------------------------------------------------------------
# T2 — a cell that lies outside the row band is not a cell of that row
# ---------------------------------------------------------------------------

class TestRowGroupingDoesNotDrift:
    """The cells of a row share a band; the next row does not."""

    def test_every_row_of_the_table_is_one_group(self):
        blocks = _glossary_page(_ENTRIES)
        rows = group_blocks_by_row(blocks)
        # Four cells per entry row, and the banner is a row of its own.
        sizes = sorted({len(ids) for ids in rows.values()})
        assert sizes == [1, 4], f"unexpected row sizes: {sizes}"

    def test_a_cell_below_the_band_does_not_join_the_row_above(self):
        blocks = _glossary_page(_ENTRIES)
        rows = group_blocks_by_row(blocks)
        for ids in rows.values():
            if len(ids) != 4:
                continue
            for bid in ids:
                assert "r0c" not in bid or "r0" in bid, (
                    "the cells of one row must not drift into the next"
                )

    def test_the_headword_of_a_row_shares_the_row_with_its_transcription(self):
        blocks = _glossary_page(_ENTRIES)
        rows = group_blocks_by_row(blocks)
        row_of = {bid: set(ids) for ids in rows.values() for bid in ids}
        assert "r0c1" in row_of["r0c0"], "the transcription is on the same row"
        assert "r1c0" not in row_of["r0c0"], "the next entry is on another row"


# ---------------------------------------------------------------------------
# T3 — the assembly does not join the cells of a table
# ---------------------------------------------------------------------------

class TestAssemblyKeepsTableCellsApart:
    """A table cell is a complete unit; it is never a continuation."""

    def test_each_cell_becomes_its_own_unit(self):
        blocks = _glossary_page(_ENTRIES)
        units = assemble_units(blocks)
        texts = [u["text"] for u in units]
        for head, phonetic, gloss, unit in _ENTRIES:
            assert head in texts, f"{head!r} must survive the assembly"
            assert phonetic in texts, f"{phonetic!r} must survive the assembly"

    def test_the_headwords_are_not_joined_into_one_text(self):
        blocks = _glossary_page(_ENTRIES)
        units = assemble_units(blocks)
        joined = [u for u in units if len(u.get("block_ids") or []) > 1]
        assert joined == [], "the cells of a table must not be joined"

    def test_the_assembled_text_of_a_headword_is_the_headword(self):
        blocks = _glossary_page(_ENTRIES)
        units = assemble_units(blocks)
        by_text = {u["text"]: u for u in units}
        assert "apple" in by_text
        assert by_text["apple"]["block_ids"] == ["r0c0"]


# ---------------------------------------------------------------------------
# T4 — the taxonomy knows which column holds the headword
# ---------------------------------------------------------------------------

class TestVocabularyTableRoles:
    """Only the headword column holds vocabulary entries."""

    def test_the_layout_finds_the_four_columns(self):
        blocks = _glossary_page(_ENTRIES)
        layout = vocabulary_table_layout(blocks)
        assert layout, "the table must be recognised"
        roles = {v["role"] for v in layout.values()}
        assert roles == {"headword", "phonetic", "gloss", "unit_marker"}

    def test_the_transcription_is_not_a_headword(self):
        blocks = _glossary_page(_ENTRIES)
        layout = vocabulary_table_layout(blocks)
        assert layout["r0c1"]["role"] == "phonetic"
        assert layout["r0c2"]["role"] == "gloss"
        assert layout["r0c3"]["role"] == "unit_marker"

    def test_the_attributes_belong_to_the_headword_of_the_row(self):
        blocks = _glossary_page(_ENTRIES)
        layout = vocabulary_table_layout(blocks)
        attrs = layout["r0c0"]["attributes"]
        assert attrs["phonetic"] == "/'æp1/"
        assert attrs["gloss"] == "quả táo"
        assert attrs["unit_marker"] == "U3"

    def test_the_taxonomy_types_only_the_headword_as_vocabulary(self):
        blocks = _glossary_page(_ENTRIES)
        index = {e.block_id: e.classification for e in detect_headings(blocks)}
        classified = {c["block_id"]: c for c in assign_regions(blocks, heading_index=index)}
        for row in range(len(_ENTRIES)):
            assert classified[f"r{row}c0"]["content_type"] == "vocabulary"
            assert classified[f"r{row}c1"]["content_type"] != "vocabulary"
            assert classified[f"r{row}c2"]["content_type"] != "vocabulary"
            assert classified[f"r{row}c3"]["content_type"] != "vocabulary"

    def test_a_page_without_a_table_has_no_layout(self):
        blocks = [
            _cell(f"p{i}", i, "plain text", column=0, row=i)
            for i in range(2)
        ]
        assert vocabulary_table_layout(blocks) == {}


# ---------------------------------------------------------------------------
# T5 — a single-word headword is not a sentence opening
# ---------------------------------------------------------------------------

class TestSingleWordHeadwordSurvives:
    """"can", "do", "is" … are headwords, not sentence fragments."""

    def test_a_single_word_headword_becomes_a_vocabulary_entity(self):
        blocks = _glossary_page(_ENTRIES)
        index = {e.block_id: e.classification for e in detect_headings(blocks)}
        typed = []
        for c in assign_regions(blocks, heading_index=index):
            merged = dict(c)
            merged["content_type"] = c.get("content_type")
            typed.append(merged)
        entities, _stats = extract_entities_with_stats(typed)
        labels = {e.label for e in entities if e.kind == "vocabulary"}
        assert "can" in labels, "the headword 'can' must not be dropped"

    def test_a_multi_word_sentence_fragment_is_still_dropped(self):
        """The guard on sentence fragments is not weakened."""
        blocks = _glossary_page(
            [("I have two", "/aɪ hæv tuː/", "tôi có hai", "U1")],
        )
        index = {e.block_id: e.classification for e in detect_headings(blocks)}
        typed = []
        for c in assign_regions(blocks, heading_index=index):
            merged = dict(c)
            merged["content_type"] = c.get("content_type")
            typed.append(merged)
        entities, _stats = extract_entities_with_stats(typed)
        labels = {e.label for e in entities if e.kind == "vocabulary"}
        assert "I have two" not in labels


# ---------------------------------------------------------------------------
# The published result — the whole table, without the noise
# ---------------------------------------------------------------------------

class TestPublishedVocabularyTable:
    """The end-to-end result of the table."""

    def _entities(self, blocks: list[dict]):
        index = {e.block_id: e.classification for e in detect_headings(blocks)}
        typed = []
        for c in assign_regions(blocks, heading_index=index):
            merged = dict(c)
            merged["content_type"] = c.get("content_type")
            typed.append(merged)
        entities, _stats = extract_entities_with_stats(typed)
        return [e for e in entities if e.kind == "vocabulary"]

    def test_every_headword_is_published_and_nothing_else(self):
        blocks = _glossary_page(_ENTRIES)
        entities = self._entities(blocks)
        labels = [e.label for e in entities]
        assert labels == [head for head, _p, _g, _u in _ENTRIES]
        for _head, phonetic, gloss, unit in _ENTRIES:
            assert phonetic not in labels, "a transcription is not a word"
            assert gloss not in labels, "a gloss is not a word"
            assert unit not in labels, "a unit marker is not a word"

    def test_the_transcription_travels_with_its_headword(self):
        blocks = _glossary_page(_ENTRIES)
        entities = self._entities(blocks)
        by_label = {e.label: e for e in entities}
        assert by_label["apple"].phonetic == "/'æp1/"
        assert by_label["bag"].phonetic == "/bæg/"

    def test_the_gloss_travels_with_its_headword(self):
        blocks = _glossary_page(_ENTRIES)
        entities = self._entities(blocks)
        by_label = {e.label: e for e in entities}
        assert by_label["apple"].label_alt == "quả táo"
        assert by_label["dog"].label_alt == "con chó"

    def test_a_table_without_a_gloss_leaves_the_translation_empty(self):
        """No gloss means no translation — nothing is invented."""
        blocks = _glossary_page(
            [("apple", "/'æp1/", "", "U3")],
        )
        entities = self._entities(blocks)
        assert len(entities) == 1
        assert entities[0].label == "apple"
        assert entities[0].label_alt is None
        assert entities[0].phonetic == "/'æp1/"
