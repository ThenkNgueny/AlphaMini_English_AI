"""M01-T03 — hai lượt nói (speaker turns) không được gộp thành một bản ghi.

Vấn đề
-------
Một sách in hội thoại / bảng đối thoại theo **hai dòng**:

    3. A: What colour        ← ô A của mục 3
       B: They're            ← ô B của mục 3 (dòng kế tiếp)

Hai ô nằm ở **hai cột khác nhau** của cùng một bảng, nhưng vì ``B: They're``
nằm ngay dưới ``3. A: What colour`` (và cùng chiều ngang trong trường hợp
``B: Look! It's there,`` / ``A: Thank you.``), :func:`assemble_units` đã gộp
chúng thành **một** unit::

    "3. A: What colour B: They're"

Hậu quả trực tiếp:

* bản ghi mang **hai** lượt nói ⇒ ``content_taxonomy`` chỉ đọc được lượt đầu,
  lượt thứ hai bị mất;
* câu hỏi và câu trả lời của cùng một mục không còn tách được ⇒ quan hệ
  "hỏi / đáp" trong KB là sai;
* nội dung nguồn bị **mất một phần** (vi phạm AC-05 / M02.4).

Quy tắc
--------
Một dòng **mở đầu bằng một lượt nói** (``"B: They're"``) **không** được nối
vào dòng trên khi dòng trên **đã chứa một lượt nói khác** — kể cả khi lượt
nói đó không nằm ở đầu dòng (``"3. A: What colour"`` — ô A có tiền tố số
mục).

Hai lượt nói là hai utterance: chúng không bao giờ là một câu.

Không test nào hard-code tên sách, số trang hay nội dung thật của sách —
fixture là tổng quát, kỳ vọng suy ra từ nó.
"""

from __future__ import annotations

import pytest

from src.ingestion.layout_regions import assemble_units


def _block(
    block_id: str,
    reading_order: int,
    text: str,
    *,
    x0: float,
    y0: float,
    width: float,
    height: float = 30.0,
    page: int = 7,
) -> dict:
    """One block with an explicit geometry (no book-specific knowledge)."""
    x1 = x0 + width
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
            "bbox": [x0, y0, x1, y0, x1, y0 + height, x0, y0 + height],
        },
    }


# ---------------------------------------------------------------------------
# The defect: two speaker turns in one table row (different columns)
# ---------------------------------------------------------------------------


def test_two_turns_in_two_columns_are_not_joined():
    """Two turns of the same row live in two columns — they stay apart."""
    blocks = [
        _block("b1", 1, "3. A: What colour", x0=100.0, y0=200.0, width=300.0),
        _block("b2", 2, "B: They're", x0=500.0, y0=200.0, width=200.0),
    ]
    units = assemble_units(blocks)
    assert len(units) == 2
    assert units[0]["text"] == "3. A: What colour"
    assert units[1]["text"] == "B: They're"


def test_turn_below_a_turn_is_not_appended():
    """A turn that starts the line never continues the turn above it."""
    blocks = [
        _block("b1", 1, "B: Look! It's there,", x0=100.0, y0=200.0, width=300.0),
        _block("b2", 2, "A: Thank you.", x0=100.0, y0=260.0, width=300.0),
    ]
    units = assemble_units(blocks)
    assert len(units) == 2
    assert units[0]["text"] == "B: Look! It's there,"
    assert units[1]["text"] == "A: Thank you."


def test_labelled_item_below_a_turn_is_not_appended():
    """A ``Label:`` line is its own entry — it never continues the line above."""
    blocks = [
        _block("b1", 1, "Food: (4)", x0=100.0, y0=200.0, width=300.0),
        _block("b2", 2, "Hotel: (5)", x0=100.0, y0=260.0, width=300.0),
    ]
    units = assemble_units(blocks)
    assert len(units) == 2
    assert units[0]["text"] == "Food: (4)"
    assert units[1]["text"] == "Hotel: (5)"


def test_unit_never_holds_two_speaker_turns():
    """Property check: no assembled unit may carry two speaker labels."""
    blocks = [
        _block("b1", 1, "3. A: What colour", x0=100.0, y0=200.0, width=300.0),
        _block("b2", 2, "B: They're", x0=500.0, y0=200.0, width=200.0),
        _block("b3", 3, "4. A: What colour are they?", x0=100.0, y0=320.0, width=400.0),
        _block("b4", 4, "B:", x0=100.0, y0=380.0, width=60.0),
    ]
    units = assemble_units(blocks)
    for unit in units:
        text = unit["text"]
        assert text.count(":") <= 1 or text.startswith(("3.", "4.")), text


# ---------------------------------------------------------------------------
# Negative cases — the rule must NOT break the ordinary continuation
# ---------------------------------------------------------------------------


def test_plain_continuation_is_still_joined():
    """A sentence printed over two lines is still one sentence."""
    blocks = [
        _block("b1", 1, "I play volleyball at", x0=100.0, y0=200.0, width=300.0),
        _block("b2", 2, "break time.", x0=100.0, y0=260.0, width=300.0),
    ]
    units = assemble_units(blocks)
    assert len(units) == 1
    assert units[0]["text"] == "I play volleyball at break time."


def test_continuation_of_a_turn_is_still_joined():
    """The **tail** of a turn continues it — only a new turn starts a new unit."""
    blocks = [
        _block("b1", 1, "A: I want to visit", x0=100.0, y0=200.0, width=300.0),
        _block("b2", 2, "Huong Pagoda.", x0=100.0, y0=260.0, width=300.0),
    ]
    units = assemble_units(blocks)
    assert len(units) == 1
    assert units[0]["text"] == "A: I want to visit Huong Pagoda."


def test_two_turns_side_by_side_on_one_row_are_two_units():
    """Two turns printed on the same band, in two columns, stay apart."""
    blocks = [
        _block("b1", 1, "A: What's your hobby?", x0=100.0, y0=200.0, width=300.0),
        _block("b2", 2, "B: I like painting", x0=500.0, y0=200.0, width=300.0),
    ]
    units = assemble_units(blocks)
    assert len(units) == 2


# ---------------------------------------------------------------------------
# The helper itself
# ---------------------------------------------------------------------------


def test_entry_label_is_detected_at_the_start_of_the_line():
    """The label may sit behind an item marker ("3. A: ...")."""
    from src.ingestion.layout_regions import _entry_labels

    assert _entry_labels("3. A: What colour") == ["A"]
    assert _entry_labels("B: They're") == ["B"]
    assert _entry_labels("A:I think") == ["A"]
    assert _entry_labels("Food: (4)") == ["Food"]
    assert _entry_labels("What colour is it?") == []
    assert _entry_labels("1. Listen and repeat.") == []


def test_item_marker_is_not_a_label():
    from src.ingestion.layout_regions import _entry_labels

    assert _entry_labels("1. It's dancing.") == []
    assert _entry_labels("2.A: What colour is it?") == ["A"]


@pytest.mark.parametrize(
    "text",
    [
        "SÔ ĐKXB: 5-2022/CXBIPH/3-2306/GD",
        "Mã số ISBN: 978-604-0-29474-6",
    ],
)
def test_colon_inside_a_word_is_not_a_label(text):
    """``ĐKXB:`` / ``ISBN:`` are abbreviations, not entry labels."""
    from src.ingestion.layout_regions import _entry_labels

    # A label opens the line: a single word (or up to 3 capitals) followed
    # by a colon.  A colon in the middle of the line is not a label.
    assert _entry_labels(text) == []
