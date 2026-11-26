"""Regression tests cho PHASE 28 — word card, hàng không phải từ vựng.

PHASE 28 sửa bảng từ vựng (Wordlist / Glossary) ở
``tests/test_phase28_vocabulary_table_regressions.py``.  Khi bảng đã
đúng, hai lỗi còn lại của pipeline lộ ra — cả hai đều nằm ở **tầng
phân loại**, không phải ở bảng:

**R1 — word card thật bị mất.**
Sách in từ vựng của hoạt động bằng **word card**: headword nằm trong
một hàng có số thứ tự ("1 | a red pen | 2") hoặc cạnh các headword
khác của card ("teddy bear | face | hands | foot").  Taxonomy cũ cho
ra khi hàng đó không "trông giống" một hàng từ, nên headword thật
("a red pen", "school playground", "teddy bear") không bao giờ tới
graph.

**R2 — phi-vocabulary lọt vào danh sách từ.**
Một chú giải bản đồ ("DANANG | HOIAN | HUE"), một huy hiệu phonics
("Aa | Bb"), đáp án của bài tick ("True | False"), ô trống điền từ
("_iger"), một dòng bị OCR cắt ("ick | baanas") đều nằm trên một
hàng thị giác, nên chỉ dựa vào hàng thì không phân biệt được với
hàng từ vựng.

Các rule mới đọc **bằng chứng của hàng và của hoạt động** — không
đọc tên sách, tên unit, số trang, hash hay danh sách nhãn:

* hàng không in từ nào (chú giải, huy hiệu, đáp án);
* nhãn là mảnh của ô khác cùng hàng (dòng bị OCR cắt);
* nhãn chứa ô trống điền từ;
* nhãn viết bằng script khác;
* nhãn là dạng rút gọn ("It's");
* nhãn là danh sách tên ("Phil and Sue");
* nhãn là một mảnh của từ trong hoạt động *viết chữ*;
* nhãn là tên riêng đứng giữa các từ viết thường.

Không test nào hard-code tên sách, unit, lesson, số trang hay số
lượng node của dữ liệu thật: fixture là tổng hợp, kỳ vọng suy ra từ
nó.
"""

from __future__ import annotations

import pytest

from src.ingestion.content_taxonomy import assign_regions
from src.ingestion.vocabulary_evidence import (
    is_contraction,
    is_fill_in_row,
    is_non_vocabulary_row,
    is_word_card,
    is_writing_activity_fragment,
    row_evidence,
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


def _vocabulary_labels(blocks: list[dict]) -> list[str]:
    entities, _stats = extract_entities_with_stats(_typed(blocks))
    return [e.label for e in entities if e.kind == "vocabulary"]


# ---------------------------------------------------------------------------
# R1 — a word card is a headword
# ---------------------------------------------------------------------------

class TestWordCardIsPublished:
    """The headword of a *word card* is vocabulary.

    A textbook prints the vocabulary of an activity in word cards: the
    headword sits in a **numbered** row (the ordinal of the card) or
    next to the **other headwords** of the card.  Both shapes are read
    from the row, never from a word list.
    """

    def test_a_numbered_row_publishes_the_headword(self):
        blocks = [
            _block("n1", 0, "1", column=0),
            _block("head", 1, "a red pen", column=1),
            _block("n2", 2, "2", column=2),
        ]
        assert "a red pen" in _vocabulary_labels(blocks)

    def test_a_row_of_headwords_publishes_every_headword(self):
        blocks = [
            _block("h1", 0, "teddy bear", column=0),
            _block("h2", 1, "face", column=1),
            _block("h3", 2, "hands", column=2),
        ]
        labels = _vocabulary_labels(blocks)
        assert "teddy bear" in labels
        assert "face" in labels

    def test_the_row_evidence_names_the_two_shapes(self):
        numbered = row_evidence("a red pen", ["1", "2", "milk"])
        assert numbered["numbered"] == 2

        card = row_evidence("teddy bear", ["face", "hands", "foot"])
        assert card["lower_words"] == 3

    def test_a_word_card_needs_a_lower_case_phrase(self):
        """A badge or a sentence is not a word card."""
        assert not is_word_card("Aa", row_evidence("Aa", ["Bb"]))
        assert not is_word_card(
            "I have two", row_evidence("I have two", ["1", "milk"])
        )

    def test_a_lone_capitalised_word_is_not_a_word_card(self):
        assert not is_word_card("Lucy", row_evidence("Lucy", ["leaf"]))


# ---------------------------------------------------------------------------
# R2 — a row that cannot hold vocabulary
# ---------------------------------------------------------------------------

class TestNonVocabularyRowsAreRejected:
    """The *shape* of the row tells a non-vocabulary row apart."""

    def test_a_map_legend_has_no_word_and_is_rejected(self):
        reason = is_non_vocabulary_row("DANANG", ["HOIAN", "HUE"])
        assert reason == "uppercase_label"

    def test_a_phonics_badge_is_rejected(self):
        assert is_non_vocabulary_row("Aa", ["Bb", "Cc"]) == "badge_label"

    def test_the_answer_of_a_tick_exercise_is_rejected(self):
        assert is_non_vocabulary_row("True", ["False"]) == "title_word"

    def test_a_cut_off_piece_of_a_row_mate_is_rejected(self):
        assert is_non_vocabulary_row("bl", ["blue"]) == "ocr_fragment"

    def test_a_blank_of_a_fill_in_the_blank_is_rejected(self):
        assert is_non_vocabulary_row("_iger", ["_endy"]) == "blank_marker"

    def test_a_gloss_in_another_script_is_rejected(self):
        assert is_non_vocabulary_row("đa chì", ["quả táo"]) == "other_script"

    def test_a_lower_case_word_of_a_word_row_keeps_its_place(self):
        """The rule never drops a word of a real vocabulary row."""
        assert is_non_vocabulary_row("milk", ["chicken", "a red pen"]) is None

    def test_a_row_of_a_map_legend_is_not_published(self):
        blocks = [
            _block("m1", 0, "DANANG", column=0),
            _block("m2", 1, "HOIAN", column=1),
            _block("m3", 2, "HUE", column=2),
        ]
        assert _vocabulary_labels(blocks) == []

    def test_a_row_of_a_phonics_badge_is_not_published(self):
        blocks = [
            _block("b1", 0, "Aa", column=0),
            _block("b2", 1, "Bb", column=1),
            _block("b3", 2, "Cc", column=2),
        ]
        assert _vocabulary_labels(blocks) == []

    def test_a_row_of_a_word_list_is_published(self):
        blocks = [
            _block("w1", 0, "milk", column=0),
            _block("w2", 1, "chicken", column=1),
            _block("w3", 2, "bread", column=2),
        ]
        labels = _vocabulary_labels(blocks)
        assert "milk" in labels
        assert "chicken" in labels


# ---------------------------------------------------------------------------
# R2b — a contracted form, a list of names, a name among lower-case words
# ---------------------------------------------------------------------------

class TestContractionsAndNames:
    """A contracted form and a list of names are not headwords."""

    @pytest.mark.parametrize("label", ["It's", "I'm", "we're"])
    def test_a_contraction_is_not_a_headword(self, label):
        assert is_contraction(label)

    @pytest.mark.parametrize("label", ["its", "item", "were", "away"])
    def test_a_plain_word_is_not_a_contraction(self, label):
        assert not is_contraction(label)

    def test_a_greeting_with_a_contraction_is_not_published(self):
        blocks = [
            _block("g1", 0, "Hi, I'm", column=0),
            _block("g2", 1, "Bye,__", column=1),
        ]
        assert _vocabulary_labels(blocks) == []

    def test_a_list_of_names_is_not_published(self):
        blocks = [_block("cast", 0, "Phil and Sue", column=0)]
        assert _vocabulary_labels(blocks) == []

    def test_a_name_among_lower_case_words_is_not_published(self):
        blocks = [
            _block("n1", 0, "lake", column=0),
            _block("n2", 1, "leaf", column=1),
            _block("n3", 2, "Lucy", column=2),
        ]
        labels = _vocabulary_labels(blocks)
        assert "Lucy" not in labels
        # the lower-case words of the row keep their place
        assert "lake" in labels
        assert "leaf" in labels


# ---------------------------------------------------------------------------
# R2c — the fill-in writing activity
# ---------------------------------------------------------------------------

class TestFillInWritingActivity:
    """The *write the missing letter* activity prints pieces, not words.

    The book prints its words with a letter left out ("__ead",
    "p__ncil", "f__sh") so the student can complete them; the OCR
    reads the piece it can still see ("ead", "ncil", "fsh").  A piece
    is a **subsequence** of a word the page prints.
    """

    def test_a_piece_of_a_word_of_the_page_is_recognised(self):
        assert is_writing_activity_fragment(
            "ead",
            "Write the letters.",
            ["head", "read", "gate", "pencil"],
        )

    def test_a_word_the_page_prints_complete_is_not_a_piece(self):
        """A word printed complete is a word, not a piece of one."""
        assert not is_writing_activity_fragment(
            "red",
            "Write the letters.",
            ["read", "head"],
            ["red"],
        )

    def test_a_piece_outside_a_writing_activity_is_not_a_piece(self):
        assert not is_writing_activity_fragment(
            "ead",
            "Listen and repeat.",
            ["head", "read"],
        )

    def test_a_two_letter_cell_is_never_a_piece(self):
        """Two letters are indistinguishable from a real headword."""
        assert not is_writing_activity_fragment(
            "ts",
            "Write the letters.",
            ["nuts", "cats"],
        )

    def test_a_fill_in_row_is_recognised(self):
        assert is_fill_in_row(
            "ouse",
            ["___ango", "_other", "_onkey"],
            ["mouse", "mango", "monkey"],
        )

    def test_a_row_with_one_complete_word_is_not_a_fill_in_row(self):
        assert not is_fill_in_row(
            "ouse",
            ["___ango", "turtle"],
            ["mouse", "mango", "turtle"],
        )


# ---------------------------------------------------------------------------
# The published result — the word list of a page
# ---------------------------------------------------------------------------

class TestPublishedWordListOfAPage:
    """The end-to-end result of a page that mixes both kinds of rows."""

    def _page(self) -> list[dict]:
        blocks: list[dict] = []
        order = 0
        # a real word row
        blocks.append(_block("w1", order, "milk", column=0, row=0))
        order += 1
        blocks.append(_block("w2", order, "chicken", column=1, row=0))
        order += 1
        # a word card
        blocks.append(_block("n1", order, "1", column=0, row=1))
        order += 1
        blocks.append(_block("card", order, "a red pen", column=1, row=1))
        order += 1
        blocks.append(_block("n2", order, "2", column=2, row=1))
        order += 1
        # a map legend
        blocks.append(_block("m1", order, "DANANG", column=0, row=2))
        order += 1
        blocks.append(_block("m2", order, "HOIAN", column=1, row=2))
        order += 1
        # a phonics badge
        blocks.append(_block("b1", order, "Aa", column=0, row=3))
        order += 1
        blocks.append(_block("b2", order, "Bb", column=1, row=3))
        order += 1
        # a cut-off piece
        blocks.append(_block("c1", order, "bl", column=0, row=4))
        order += 1
        blocks.append(_block("c2", order, "blue", column=1, row=4))
        return blocks

    def test_the_real_entries_are_published_and_the_noise_is_not(self):
        labels = _vocabulary_labels(self._page())
        assert "milk" in labels
        assert "chicken" in labels
        assert "a red pen" in labels
        for noise in ("DANANG", "HOIAN", "Aa", "Bb", "bl"):
            assert noise not in labels, f"{noise!r} is not vocabulary"

    def test_the_cut_off_piece_does_not_shadow_its_word(self):
        labels = _vocabulary_labels(self._page())
        assert "blue" in labels
        assert "bl" not in labels
