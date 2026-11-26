"""M03.4 — Coreference resolution (rule-based, giới hạn phạm vi).

Vấn đề
-------
Đặc tả M03.4 yêu cầu đánh giá khả năng xử lý đại từ, tham chiếu ngược và
tham chiếu tới cụm danh từ trước đó — và nêu rõ: *"nếu không đủ căn cứ
để giải quyết tham chiếu thì phải giữ trạng thái chưa xác định"*.

Trước PHASE 31 tầng mapping **không** có bước này: "It is brown." được
publish như một câu ví dụ mà không ai biết "It" chỉ "a school bag" ở câu
trước.  Người dùng hỏi "What does it refer to?" thì KB không có cách
trả lời.

Phạm vi
-------
Hai phạm vi, cả hai đều **có bằng chứng trong nguồn**:

* **block** — đại từ và tiền tố của nó nằm trong *cùng một* bản ghi
  ("I have a school bag. It is brown.").
* **dialogue** — đại từ nằm ở lượt nói sau và tiền tố nằm ở lượt nói
  trước, trong cùng một đoạn hội thoại.

Không vượt ra ngoài hai phạm vi đó: một bản ghi ở trang khác không phải
bằng chứng cho quan hệ này.

Căn cứ giải quyết
------------------
Chỉ giải quyết được khi nguồn **cho phép**:

* ``it`` → tiền tố là cụm danh từ **không phải tên riêng** ("a school
  bag", "a pen"): "it" không chỉ người trong tiếng Anh.
* ``they`` → tiền tố là cụm danh từ **số nhiều** ("a monkey, a tiger
  and many peacocks").
* ``he / she / his / her / him`` → tiền tố là **tên riêng**, nhưng nguồn
  **không** nói cho biết tên đó là nam hay nữ ⇒ **không đủ căn cứ**, phải
  giữ trạng thái chưa xác định.

Không test nào hard-code tên sách, số trang hay nội dung thật của sách:
fixture là tổng quát, kỳ vọng suy ra từ nó.
"""

from __future__ import annotations

from src.mapping.coreference import (
    UNRESOLVED,
    resolve_coreference_in_block,
    resolve_coreference_in_dialogue,
    resolve_coreferences,
)


# ---------------------------------------------------------------------------
# Block scope: the pronoun and its antecedent are in the same record
# ---------------------------------------------------------------------------


def test_it_resolves_to_the_noun_phrase_before_it():
    """"It" points at the noun phrase that precedes it in the record."""
    resolution = resolve_coreference_in_block("I have a school bag. It is brown.")

    assert resolution is not None
    assert resolution.pronoun == "it"
    assert resolution.antecedent == "a school bag"
    assert resolution.scope == "block"
    assert resolution.resolved is True


def test_a_record_without_a_pronoun_resolves_nothing():
    """No pronoun => no coreference (nothing is invented)."""
    assert resolve_coreference_in_block("I have a school bag.") is None


def test_a_pronoun_without_an_antecedent_stays_unknown():
    """The pronoun comes first — there is nothing to point at."""
    resolution = resolve_coreference_in_block("It is brown.")

    assert resolution is not None
    assert resolution.pronoun == "it"
    assert resolution.antecedent is None
    assert resolution.resolved is False


def test_the_antecedent_is_the_nearest_noun_phrase():
    """With two noun phrases the nearest one wins."""
    resolution = resolve_coreference_in_block(
        "I have a school bag and a pen. It is black."
    )

    assert resolution is not None
    assert resolution.antecedent == "a pen"


def test_a_proper_name_cannot_be_the_antecedent_of_it():
    """"It" does not refer to a person in English."""
    resolution = resolve_coreference_in_block("This is Ben. It is blue.")

    assert resolution is not None
    assert resolution.resolved is False


def test_a_person_pronoun_with_a_proper_name_stays_unknown():
    """The source does not say whether the name is male or female."""
    resolution = resolve_coreference_in_block("This is Ben. He has a pencil.")

    assert resolution is not None
    assert resolution.pronoun == "he"
    assert resolution.antecedent == "Ben"
    assert resolution.resolved is False


def test_they_resolves_to_a_plural_phrase():
    """"They" refers to more than one thing."""
    resolution = resolve_coreference_in_block(
        "A monkey and a tiger are here. They can see many animals."
    )

    assert resolution is not None
    assert resolution.pronoun == "they"
    assert resolution.resolved is True
    assert resolution.antecedent is not None


def test_they_does_not_resolve_to_a_single_noun():
    """"They" cannot point at one thing."""
    resolution = resolve_coreference_in_block(
        "A monkey is here. They can see many animals."
    )

    assert resolution is not None
    assert resolution.resolved is False


def test_only_the_first_pronoun_of_a_record_is_resolved():
    """One record yields one coreference — the resolution stays unambiguous."""
    resolution = resolve_coreference_in_block(
        "I have a school bag. It is brown. It is heavy."
    )

    assert resolution is not None
    assert resolution.pronoun == "it"


# ---------------------------------------------------------------------------
# Dialogue scope: the antecedent is in the previous turn
# ---------------------------------------------------------------------------


def test_in_a_dialogue_the_antecedent_is_the_previous_turn():
    """The turn before carries the noun phrase the pronoun points at."""
    resolution = resolve_coreference_in_dialogue(
        ["Look at my school bag.", "It is blue."]
    )

    assert resolution is not None
    assert resolution.pronoun == "it"
    assert resolution.antecedent == "my school bag"
    assert resolution.scope == "dialogue"
    assert resolution.resolved is True


def test_a_dialogue_without_a_previous_turn_stays_unknown():
    """The first turn has no antecedent — the state stays unknown."""
    resolution = resolve_coreference_in_dialogue(["It is blue."])

    assert resolution is not None
    assert resolution.pronoun == "it"
    assert resolution.antecedent is None
    assert resolution.resolved is False


def test_a_dialogue_turn_without_a_pronoun_is_not_a_resolution():
    """Nothing to resolve when no turn carries a pronoun."""
    assert resolve_coreference_in_dialogue(["Look at my bag.", "Nice!"]) is None


def test_the_antecedent_does_not_come_from_the_next_turn():
    """The antecedent is *before* the pronoun, never after it."""
    resolution = resolve_coreference_in_dialogue(
        ["It is blue.", "Look at my school bag."]
    )

    # The pronoun is in the first turn — there is nothing before it.
    assert resolution is not None
    assert resolution.pronoun == "it"
    assert resolution.antecedent is None
    assert resolution.resolved is False


# ---------------------------------------------------------------------------
# The combined pass
# ---------------------------------------------------------------------------


def test_resolve_coreferences_covers_a_record_and_a_dialogue():
    """The combined pass resolves both scopes in one call."""
    records = [
        {"kind": "example_sentence", "text": "I have a school bag. It is brown."},
        {
            "kind": "dialogue",
            "turns": ["Look at my school bag.", "It is blue."],
        },
    ]

    resolutions = resolve_coreferences(records)

    assert len(resolutions) == 2
    scopes = {r.scope for r in resolutions}
    assert scopes == {"block", "dialogue"}


def test_an_unresolved_pronoun_is_reported_as_unknown():
    """The unknown state is kept — it is not silently dropped."""
    records = [{"kind": "example_sentence", "text": "This is Ben. He has a pencil."}]

    resolutions = resolve_coreferences(records)

    assert len(resolutions) == 1
    assert resolutions[0].resolved is False
    # The candidate is kept (it is what the operator needs to see), but the
    # reference itself is **not** resolved.
    assert resolutions[0].antecedent == "Ben"
    assert resolutions[0].state == UNRESOLVED


def test_the_unknown_marker_is_explicit():
    """The unresolved state has a named marker, not ``None``."""
    assert UNRESOLVED is not None
    assert UNRESOLVED != ""
