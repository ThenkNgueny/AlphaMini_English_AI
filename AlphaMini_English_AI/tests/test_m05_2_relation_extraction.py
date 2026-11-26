"""M05.2 — Relation extraction: mục từ vựng ↔ câu ví dụ.

Vấn đề
-------
Đặc tả M05.2 yêu cầu *"phân tích và biểu diễn những quan hệ thực sự có
trong dữ liệu"* và *"không được tự ý tạo ra quan hệ mà câu nguồn không
hỗ trợ"*.  Trước PHASE 31 tầng mapping **không** trích được quan hệ
nào: mỗi entity được publish độc lập, không entity nào trỏ tới entity
khác ngoài link cấu trúc (``ex:relatedTo`` → Track/Lesson).

Quan hệ có **bằng chứng thật** trong corpus này là: một mục từ vựng
được dạy ở trang N và một câu dùng từ đó ở **cùng trang N** — "cooking"
được dạy, và "I like cooking." là câu ví dụ in ngay bên dưới.  Quan hệ
này đã có chỗ để nằm trong ontology: ``ex:exampleSentence``
(``rdfs:domain ex:VocabularyItem``), và shape ``ex:VocabularyItemShape``
đã ràng buộc nó (``sh:maxCount 1``, Literal).

Vì vậy M05.2 **không cần** thêm class/property mới — và không được thêm:
ontology đã commit là nguồn sự thật (M04.2).

Quy tắc
--------
1. Headword của mục từ vựng phải xuất hiện trong câu dưới dạng **token
   riêng** (không phải substring: "run" không match "running").
2. Câu phải ở **cùng trang** — quan hệ giữa hai trang không có bằng
   chứng trong nguồn.
3. Câu phải là nội dung dạy được (``example_sentence`` /
   ``sentence_pattern`` / ``dialogue``), không phải chỉ dẫn hay bài tập.
4. Một mục từ vựng chỉ nhận **một** câu ví dụ (``sh:maxCount 1``); khi
   có nhiều ứng viên thì ưu tiên theo thứ tự loại nội dung, rồi theo
   câu dài hơn, rồi theo thứ tự đọc.
5. Khi **không** có ứng viên nào khớp thì **không** tạo quan hệ — thiếu
   bằng chứng là không có quan hệ, không phải "chưa biết".

Không test nào hard-code tên sách, số trang hay headword thật: fixture là
tổng quát, kỳ vọng suy ra từ nó.
"""

from __future__ import annotations

import pytest

from src.mapping.entity_extractor import EntitySuggestion
from src.mapping.relation_extractor import (
    extract_relations,
    relations_by_subject,
)
from src.ontology.loader import ONTOLOGY_NS, RESOURCE_NS


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _ent(
    kind: str,
    label: str,
    *,
    page: int = 10,
    ro: int = 1,
    class_name: str | None = None,
) -> EntitySuggestion:
    """One entity suggestion (no book-specific knowledge)."""
    cls = class_name or {
        "vocabulary": "VocabularyItem",
        "example_sentence": "SentencePattern",
        "sentence_pattern": "SentencePattern",
        "dialogue": "Dialogue",
        "instruction": "Instruction",
        "exercise": "Exercise",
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
    )


# ---------------------------------------------------------------------------
# The relation itself
# ---------------------------------------------------------------------------


def test_headword_mentioned_in_a_sentence_gives_a_relation():
    """The vocabulary item is taught and used in the sentence on the page."""
    vocab = _ent("vocabulary", "cooking", page=10, ro=1)
    sentence = _ent("example_sentence", "I like cooking.", page=10, ro=2)

    relations = extract_relations([vocab, sentence])

    assert len(relations) == 1
    rel = relations[0]
    assert rel.subject_instance_uri == vocab.instance_uri
    assert rel.object_instance_uri == sentence.instance_uri
    # ``ex:exampleSentence`` là datatype property (domain VocabularyItem) —
    # đây là property đã có sẵn trong ontology, M05.2 không thêm property.
    assert rel.relation == "exampleSentence"
    assert rel.object_label == "I like cooking."
    assert rel.evidence == "headword_mention"


def test_a_word_that_is_never_mentioned_gives_no_relation():
    """No mention in the source => no relation (never invented)."""
    vocab = _ent("vocabulary", "kite", page=10, ro=1)
    sentence = _ent("example_sentence", "I like cooking.", page=10, ro=2)

    assert extract_relations([vocab, sentence]) == []


def test_the_match_is_a_whole_token_not_a_substring():
    """"run" must not match "running" — the word is not the same word."""
    vocab = _ent("vocabulary", "run", page=10, ro=1)
    sentence = _ent("example_sentence", "She is running.", page=10, ro=2)

    assert extract_relations([vocab, sentence]) == []


def test_a_multi_word_headword_matches_the_whole_phrase():
    """A phrase headword needs the whole phrase in the sentence."""
    vocab = _ent("vocabulary", "play volleyball", page=10, ro=1)
    sentence = _ent("example_sentence", "I play volleyball at break time.", page=10, ro=2)

    relations = extract_relations([vocab, sentence])

    assert len(relations) == 1
    assert relations[0].subject_instance_uri == vocab.instance_uri


def test_a_phrase_headword_does_not_match_a_part_of_itself():
    """A phrase needs every word of it — "play" alone is not the phrase."""
    vocab = _ent("vocabulary", "play volleyball", page=10, ro=1)
    sentence = _ent("example_sentence", "I play football.", page=10, ro=2)

    assert extract_relations([vocab, sentence]) == []


def test_a_sentence_on_another_page_is_not_evidence():
    """The relation needs evidence on the same page."""
    vocab = _ent("vocabulary", "cooking", page=10, ro=1)
    sentence = _ent("example_sentence", "I like cooking.", page=11, ro=2)

    assert extract_relations([vocab, sentence]) == []


def test_content_that_is_not_learnable_text_is_not_an_example():
    """An instruction or an exercise is not an example of the word."""
    vocab = _ent("vocabulary", "cooking", page=10, ro=1)
    instruction = _ent("instruction", "Listen and number.", page=10, ro=2)
    exercise = _ent("exercise", "1. cooking", page=10, ro=3)

    assert extract_relations([vocab, instruction, exercise]) == []


def test_the_example_sentence_must_be_a_sentence():
    """A bare word that equals the headword is not an example sentence."""
    vocab = _ent("vocabulary", "cooking", page=10, ro=1)
    bare = _ent("dialogue", "cooking", page=10, ro=2)

    assert extract_relations([vocab, bare]) == []


# ---------------------------------------------------------------------------
# Ambiguity: the shape allows only one example per vocabulary item
# ---------------------------------------------------------------------------


def test_when_several_candidates_exist_the_learned_sentence_wins():
    """A dialogue fragment and a full sentence mention the same word."""
    vocab = _ent("vocabulary", "painting", page=10, ro=1)
    dialogue = _ent("dialogue", "a. painting", page=10, ro=2)
    sentence = _ent("example_sentence", "I like painting.", page=10, ro=3)

    relations = extract_relations([vocab, dialogue, sentence])

    assert len(relations) == 1
    assert relations[0].object_instance_uri == sentence.instance_uri


def test_a_vocabulary_item_never_gets_two_examples():
    """``sh:maxCount 1`` on ``ex:exampleSentence`` — one relation at most."""
    vocab = _ent("vocabulary", "painting", page=10, ro=1)
    first = _ent("example_sentence", "I like painting.", page=10, ro=2)
    second = _ent("example_sentence", "Painting is fun.", page=10, ro=3)

    relations = extract_relations([vocab, first, second])

    assert len(relations) == 1


def test_the_chosen_example_is_the_most_complete_sentence():
    """Between two candidates of the same kind the fuller sentence wins."""
    vocab = _ent("vocabulary", "painting", page=10, ro=1)
    short = _ent("example_sentence", "Painting.", page=10, ro=2)
    full = _ent("example_sentence", "I like painting very much.", page=10, ro=3)

    relations = extract_relations([vocab, short, full])

    assert relations[0].object_instance_uri == full.instance_uri


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def test_relations_by_subject_is_keyed_by_the_vocabulary_instance():
    vocab = _ent("vocabulary", "cooking", page=10, ro=1)
    sentence = _ent("example_sentence", "I like cooking.", page=10, ro=2)

    by_subject = relations_by_subject(extract_relations([vocab, sentence]))

    assert vocab.instance_uri in by_subject
    assert by_subject[vocab.instance_uri][0].object_instance_uri == sentence.instance_uri


def test_no_entities_gives_no_relation():
    assert extract_relations([]) == []


def test_entities_without_a_vocabulary_item_give_no_relation():
    """Only a vocabulary item can be the subject of the relation."""
    sentence = _ent("example_sentence", "I like cooking.", page=10, ro=2)
    other = _ent("sentence_pattern", "What do you like?", page=10, ro=1)

    assert extract_relations([sentence, other]) == []


# ---------------------------------------------------------------------------
# Integration: the relation reaches the RDF graph
# ---------------------------------------------------------------------------


def test_the_relation_is_published_in_the_graph():
    """The RDF graph carries the relation the extractor found."""
    from rdflib import Graph, URIRef

    from src.mapping.triple_builder import build_triples
    from src.ontology.loader import ONTOLOGY_NS

    vocab = _ent("vocabulary", "cooking", page=10, ro=1)
    sentence = _ent("example_sentence", "I like cooking.", page=10, ro=2)

    g = build_triples([], [vocab, sentence])

    subject = URIRef(vocab.instance_uri)
    assert (
        subject,
        URIRef(ONTOLOGY_NS + "exampleSentence"),
        None,
    ) in g
    assert str(g.value(subject, URIRef(ONTOLOGY_NS + "exampleSentence"))) == (
        "I like cooking."
    )


def test_a_vocabulary_item_without_an_example_publishes_no_example_sentence():
    """No mention in the source => the property stays absent."""
    from rdflib import URIRef

    from src.mapping.triple_builder import build_triples
    from src.ontology.loader import ONTOLOGY_NS

    vocab = _ent("vocabulary", "kite", page=10, ro=1)
    sentence = _ent("example_sentence", "I like cooking.", page=10, ro=2)

    g = build_triples([], [vocab, sentence])

    assert g.value(
        URIRef(vocab.instance_uri), URIRef(ONTOLOGY_NS + "exampleSentence")
    ) is None


def test_a_vocabulary_item_with_an_example_keeps_only_one_example_sentence():
    """``sh:maxCount 1`` — the graph must not carry two examples."""
    from rdflib import URIRef

    from src.mapping.triple_builder import build_triples
    from src.ontology.loader import ONTOLOGY_NS

    vocab = _ent("vocabulary", "painting", page=10, ro=1)
    first = _ent("example_sentence", "I like painting.", page=10, ro=2)
    second = _ent("example_sentence", "Painting is fun.", page=10, ro=3)

    g = build_triples([], [vocab, first, second])

    values = list(
        g.objects(
            URIRef(vocab.instance_uri), URIRef(ONTOLOGY_NS + "exampleSentence")
        )
    )
    assert len(values) == 1


# ---------------------------------------------------------------------------
# Coreference (M03.4) does NOT create relations on its own
# ---------------------------------------------------------------------------


def test_a_pronoun_in_a_later_turn_does_not_create_a_second_relation():
    """The headword is in the previous turn — the mention already counts.

    Measured on the real corpus: the coreference path adds **no** relation
    that the direct mention has not already found.  When the headword sits
    in the previous turn, that turn is itself a candidate, so the direct
    mention wins; when the turn only uses a pronoun, M03.4 keeps the state
    *unknown* and no relation is invented.
    """
    vocab = _ent("vocabulary", "school bag", page=10, ro=1)
    first_turn = _ent("dialogue", "Look at my school bag.", page=10, ro=2)
    second_turn = _ent("dialogue", "It is brown.", page=10, ro=3)

    relations = extract_relations([vocab, first_turn, second_turn])

    # Exactly one relation — the direct mention.  The pronoun turn does
    # not add a second one.
    assert len(relations) == 1
    assert relations[0].evidence == "headword_mention"
    assert relations[0].object_instance_uri == first_turn.instance_uri


def test_a_pronoun_with_no_mention_gives_no_relation():
    """The pronoun points at something else — no relation is invented."""
    vocab = _ent("vocabulary", "school bag", page=10, ro=1)
    first_turn = _ent("dialogue", "Look at my pencil box.", page=10, ro=2)
    second_turn = _ent("dialogue", "It is black.", page=10, ro=3)

    assert extract_relations([vocab, first_turn, second_turn]) == []


def test_an_unresolved_pronoun_gives_no_relation():
    """No antecedent in scope => no relation (M03.4 keeps it unknown)."""
    vocab = _ent("vocabulary", "school bag", page=10, ro=1)
    only_turn = _ent("dialogue", "It is brown.", page=10, ro=2)

    assert extract_relations([vocab, only_turn]) == []


