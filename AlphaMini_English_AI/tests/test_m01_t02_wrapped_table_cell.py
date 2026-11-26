"""M01-T02 — ô bảng bị wrap: dòng 2 của một câu không phải headword.

Vấn đề
-------
Ở **Book map** (trang 5 sách Global Success) cột "Sentence patterns" in
một ô hai dòng::

    She's having
    noodles.

Dòng 2 là phần còn lại của câu, không phải một headword.  Nhưng:

* ``layout_regions.assemble_units`` **không** gộp hai dòng của cùng ô
  (mọi ô bảng là một unit riêng — đúng, vì ô bảng là đơn vị hoàn chỉnh);
* ``content_taxonomy`` gán ô một từ bằng nhánh ``word_table_row`` ⇒
  ``noodles.`` thành ``vocabulary/table_cell``;
* ``mapping.entity_extractor`` bỏ qua ô đó (structural/index skip)
  ⇒ headword giả, không sinh entity.

Kết quả: bản ghi ``vocabulary`` không có entity, và câu ``She's having
noodles.`` không bao giờ tới đồ thị.

Quy tắc
--------
Một ô bảng **wrap** (nội dung của ô nằm trên hai dòng) được nhận ra khi
**cả hai** dòng cùng nằm trong một ô của bảng:

1. dòng dưới là **một token đã đóng** ("noodles." — một từ + dấu kết
   thúc câu);
2. dòng trên **chưa kết thúc** ("She's having" — không có dấu kết
   thúc câu);
3. hai dòng nằm trong **cùng cột** (chồng ngang) và **liền nhau theo
   chiều dọc**;
4. dòng trên **không** phải lượt nói có tên người nói ("A: I think").

Khi đó hai dòng là **một** ô: dòng trên mang text đã ghép
("She's having noodles."), dòng dưới là ``continuation_line``.

Không test nào hard-code tên sách, số trang, tên unit hay headword thật:
fixture là tổng quát, kỳ vọng suy ra từ nó.
"""

from __future__ import annotations

import pytest

from src.ingestion.dataset_writer import _serialize_page_blocks
from src.ingestion.layout_regions import assemble_units


#: The x positions of the cells of one row.
_X = (100.0, 400.0, 700.0, 1000.0)


def _block(
    block_id: str,
    reading_order: int,
    text: str,
    *,
    column: int = 0,
    row: int = 0,
    row_height: float = 60.0,
    page: int = 7,
    height: float = 30.0,
    x0: float | None = None,
    width: float = 180.0,
) -> dict:
    """One block with a geometry the row/column grouping can use."""
    left = _X[column] if x0 is None else x0
    x1 = left + width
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
            "bbox": [left, y0, x1, y0, x1, y1, left, y1],
        },
    }


def _records(blocks: list[dict]) -> dict[str, dict]:
    """The Dataset records of the page, as the writer produces them."""
    return {
        str(r.get("block_id")): r
        for r in _serialize_page_blocks(page_num=1, blocks=blocks)
    }


# ---------------------------------------------------------------------------
# The wrapped cell — the two lines are ONE cell
# ---------------------------------------------------------------------------

class TestWrappedTableCell:
    """A cell that wraps over two lines is one cell, not two entries."""

    def _wrapped_page(self) -> list[dict]:
        """A table whose last column holds a cell that wraps.

        The layout mirrors a book map: four columns, and the cell of the
        last column is printed on two lines.
        """
        return [
            # --- header row (four cells on one band)
            _block("h0", 1, "Unit", column=0, row=0),
            _block("h1", 2, "Phonics", column=1, row=0),
            _block("h2", 3, "Vocabulary", column=2, row=0),
            _block("h3", 4, "Sentence patterns", column=3, row=0),
            # --- the first data row
            _block("a0", 5, "In the shop", column=0, row=1),
            _block("a1", 6, "Oo", column=1, row=1),
            _block("a2", 7, "clocks, locks,", column=2, row=1),
            _block("a3", 8, "How many clocks?", column=3, row=1),
            # --- the second data row: the LAST column wraps
            _block("b0", 9, "At the bus stop", column=0, row=2),
            _block("b1", 10, "Mm", column=1, row=2),
            _block("b2", 11, "noodles, nuts", column=2, row=2),
            _block("b3", 12, "She's having", column=3, row=2),
            _block("b4", 13, "noodles.", column=3, row=3),
        ]

    def test_the_two_lines_of_the_wrapped_cell_are_not_two_units(self):
        units = assemble_units(self._wrapped_page())
        texts = [u["text"] for u in units]
        assert "She's having noodles." in texts
        assert "noodles." not in texts, (
            "the second line of a wrapped cell is part of the cell, "
            "not a unit of its own"
        )

    def test_the_wrapped_cell_is_not_a_headword(self):
        records = _records(self._wrapped_page())
        assert records["b3"]["content_type"] != "vocabulary"
        assert records["b4"]["content_type"] != "vocabulary"

    def test_the_wrapped_cell_carries_the_whole_sentence(self):
        records = _records(self._wrapped_page())
        assert records["b3"]["assembled_text"] == "She's having noodles."

    def test_the_second_line_is_a_continuation_line(self):
        records = _records(self._wrapped_page())
        assert records["b4"]["content_subtype"] == "continuation_line"

    def test_the_real_headword_of_the_row_stays_vocabulary(self):
        """The fix must not touch the genuine vocabulary cell."""
        records = _records(self._wrapped_page())
        assert records["b2"]["content_type"] == "vocabulary"


# ---------------------------------------------------------------------------
# The signals are required — one signal is not enough
# ---------------------------------------------------------------------------

class TestWrappedCellNeedsBothSignals:
    """A closed token under a finished line stays a cell of its own."""

    def test_a_closed_token_under_a_finished_line_is_not_joined(self):
        blocks = [
            _block("h0", 1, "Unit", column=0, row=0),
            _block("h1", 2, "Phonics", column=1, row=0),
            _block("h2", 3, "Vocabulary", column=2, row=0),
            _block("b0", 4, "He's running.", column=0, row=1),
            _block("b1", 5, "noodles.", column=1, row=1),
        ]
        units = assemble_units(blocks)
        texts = [u["text"] for u in units]
        assert "noodles." in texts
        assert "He's running. noodles." not in texts

    def test_a_closed_token_under_a_speaker_turn_is_not_joined(self):
        """A dialogue turn is never swallowed by the line above it."""
        blocks = [
            _block("h0", 1, "Unit", column=0, row=0),
            _block("h1", 2, "Phonics", column=1, row=0),
            _block("h2", 3, "Vocabulary", column=2, row=0),
            _block("b0", 4, "A: I think", column=0, row=1),
            _block("b1", 5, "peaceful.", column=1, row=1),
        ]
        units = assemble_units(blocks)
        texts = [u["text"] for u in units]
        assert "peaceful." in texts
        assert "A: I think peaceful." not in texts

    def test_a_closed_token_outside_a_table_uses_the_ordinary_path(self):
        """Without a table there is no cell to wrap.

        The ordinary continuation path still joins the two lines — a
        paragraph that wraps over two OCR lines is **one** sentence
        ("It's about" + "kilometres." in the corpus).  The wrapped-cell
        rule must not change that: it only decides what happens to a
        line that the ordinary path would refuse.
        """
        blocks = [
            _block("b0", 1, "She's having", column=0, row=0),
            _block("b1", 2, "noodles.", column=0, row=1),
        ]
        units = assemble_units(blocks)
        texts = [u["text"] for u in units]
        assert texts == ["She's having noodles."], (
            "outside a table the ordinary path joins the paragraph — "
            "the wrapped-cell rule has nothing to add"
        )

    def test_a_narrow_line_under_a_wide_line_stays_apart(self):
        """The wrapped-cell rule joins only what the ordinary path refuses.

        A line that is much narrower than the one above it is not the
        second half of a sentence — it is a cell of its own.  Inside a
        table the wrapped-cell rule joins it (a cell printed over two
        lines); outside a table nothing joins it.
        """
        blocks = [
            _block("b0", 1, "She's having", column=0, row=0, width=400.0),
            _block(
                "b1", 2, "noodles.", column=0, row=1, width=60.0, x0=100.0
            ),
        ]
        units = assemble_units(blocks)
        texts = [u["text"] for u in units]
        assert "noodles." in texts
        assert "She's having noodles." not in texts


# ---------------------------------------------------------------------------
# The regression: the glossary cells stay apart
# ---------------------------------------------------------------------------

class TestGlossaryCellsStayApart:
    """A table of headwords must not be merged by the new rule."""

    def test_the_headwords_stay_separate_units(self):
        blocks = [
            _block("r0c0", 1, "apple", column=0, row=0),
            _block("r0c1", 2, "/ˈæp.əl/", column=1, row=0),
            _block("r0c2", 3, "quả táo", column=2, row=0),
            _block("r1c0", 4, "bag", column=0, row=1),
            _block("r1c1", 5, "/bæɡ/", column=1, row=1),
            _block("r1c2", 6, "cái túi", column=2, row=1),
        ]
        units = assemble_units(blocks)
        joined = [u for u in units if len(u.get("block_ids") or []) > 1]
        assert joined == [], "the cells of a table must not be joined"


# ---------------------------------------------------------------------------
# The fingerprint — the assembly decides the content of a cell
# ---------------------------------------------------------------------------

def test_the_assembly_is_part_of_the_pipeline_fingerprint():
    from src.web.pipeline_fingerprint import PIPELINE_MODULES

    assert "src.ingestion.layout_regions" in PIPELINE_MODULES


def test_the_assembly_declares_its_version():
    from src.ingestion import layout_regions

    assert layout_regions.__version__
