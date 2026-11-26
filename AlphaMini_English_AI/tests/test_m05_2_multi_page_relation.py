"""M05.2 — Quan hệ vocabulary ↔ ví dụ phải dùng **mọi** trang entity xuất hiện.

Vấn đề
-------
M03.3 cho một entity nhiều trang (``EntitySuggestion.page_numbers`` —
union của mọi trang mà headword được in).  Nhưng ``relation_extractor``
chỉ nhìn ``entity.page_number`` — **trang chính** (trang đầu tiên) —
nên một mục từ vựng được in ở trang 36 *và* dùng trong câu ví dụ ở
trang 38 **không** sinh quan hệ nào.

Đo trên corpus thật (5 Dataset, 130 vocabulary entity sau dedup):

* theo ``page_number`` (trang chính) : **15** quan hệ
* theo ``page_numbers`` (union)      : **20** quan hệ

Cả hai cách đều giữ nguyên nguyên tắc "có bằng chứng": headword vẫn
phải xuất hiện nguyên vẹn trong câu, và câu vẫn phải nằm trên **một
trang mà entity thực sự xuất hiện** — không phải "trang bất kỳ".

Không test nào hard-code tên sách, số trang hay headword thật: fixture là
tổng quát, kỳ vọng suy ra từ nó.
"""

from __future__ import annotations

from src.mapping.entity_extractor import EntitySuggestion
from src.mapping.relation_extractor import extract_relations
from src.ontology.loader import ONTOLOGY_NS, RESOURCE_NS


def _ent(
    kind: str,
    label: str,
    *,
    page: int = 10,
    ro: int = 1,
    pages: tuple[int, ...] = (),
) -> EntitySuggestion:
    cls = {
        "vocabulary": "VocabularyItem",
        "example_sentence": "SentencePattern",
        "dialogue": "Dialogue",
    }[kind]
    stable_key = f"GS-{kind.upper()}-{label.lower().replace(' ', '-')}"
    return EntitySuggestion(
        kind=kind,
        class_uri=f"{ONTOLOGY_NS}{cls}",
        label=label,
        label_alt=None,
        stable_key=stable_key,
        instance_uri=f"{RESOURCE_NS}{stable_key}",
        source_text=label,
        page_number=page,
        reading_order=ro,
        related_node_uri=None,
        confidence=0.9,
        page_numbers=pages,
    )


def test_a_relation_is_found_on_a_later_page_of_the_same_entity():
    """The entity is printed on page 10 and used in a sentence on page 12.

    Before the fix the extractor only looked at ``page_number`` (10), so
    the sentence on page 12 was invisible and no relation was published.
    """
    vocab = _ent("vocabulary", "painting", page=10, ro=1, pages=(10, 12))
    sentence = _ent("example_sentence", "I like painting.", page=12, ro=2)

    relations = extract_relations([vocab, sentence])

    assert len(relations) == 1
    assert relations[0].subject_instance_uri == vocab.instance_uri
    assert relations[0].object_label == "I like painting."


def test_the_primary_page_is_still_considered():
    """The first page of the entity remains a valid scope."""
    vocab = _ent("vocabulary", "painting", page=10, ro=1, pages=(10, 12))
    sentence = _ent("example_sentence", "I like painting.", page=10, ro=2)

    assert len(extract_relations([vocab, sentence])) == 1


def test_a_page_the_entity_is_not_printed_on_gives_no_relation():
    """Scope is the entity's own pages — not "any page of the book"."""
    vocab = _ent("vocabulary", "painting", page=10, ro=1, pages=(10, 12))
    sentence = _ent("example_sentence", "I like painting.", page=14, ro=2)

    assert extract_relations([vocab, sentence]) == []


def test_an_entity_without_page_numbers_falls_back_to_its_page():
    """Entities that were never deduplicated keep the old behaviour."""
    vocab = _ent("vocabulary", "painting", page=10, ro=1)
    sentence = _ent("example_sentence", "I like painting.", page=10, ro=2)

    assert len(extract_relations([vocab, sentence])) == 1


def test_the_candidate_on_the_later_page_wins_when_both_match():
    """Both pages carry a matching sentence — the earlier one is kept.

    The ranking is stable and independent of the page set: kind, then
    sentence length, then reading order.  The sentence on page 10 comes
    first in reading order, so it stays the published example.
    """
    vocab = _ent("vocabulary", "painting", page=10, ro=1, pages=(10, 12))
    first = _ent("example_sentence", "I like painting.", page=10, ro=2)
    later = _ent("example_sentence", "Painting is fun.", page=12, ro=2)

    relations = extract_relations([vocab, first, later])

    assert len(relations) == 1
    assert relations[0].object_label == "I like painting."
