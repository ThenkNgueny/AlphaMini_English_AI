# M03.3 — one vocabulary item may appear on several pages.
#
# The specification (M03.3) requires handling "the same entity appearing
# on several pages".  But link() DEDUPS entities by stable_key, and the
# stable key of a vocabulary item is built from its headword alone --
# so "ball" on page 12 survives while "ball" on page 22 is dropped, and
# the graph then says the word is only on the first page.
#
# A question about page 22 therefore answers with the words of page 12.
# The M09.5 evaluation measured this: 12 of 44 cases failed, all of
# them "vocabulary on page N".
#
# The fix must keep ONE identity for the word (the graph must not grow
# a duplicate entity per page) and still record EVERY page it appears
# on.  ``ex:appearsOnPage`` already exists in the ontology with no
# maxCount -- it is the property that says "this item shows up here".

from __future__ import annotations

import pytest

from src.mapping.entity_extractor import EntitySuggestion
from src.mapping.linking import link
from src.ontology.loader import ONTOLOGY_NS, RESOURCE_NS


def _ent(label: str, *, page: int, ro: int = 1) -> EntitySuggestion:
    sk = f"GS-VOCAB-{label.replace(' ', '-')}"
    return EntitySuggestion(
        kind="vocabulary",
        class_uri=f"{ONTOLOGY_NS}VocabularyItem",
        label=label,
        label_alt=None,
        stable_key=sk,
        instance_uri=f"{RESOURCE_NS}{sk}",
        source_text=label,
        page_number=page,
        reading_order=ro,
        related_node_uri=None,
        confidence=0.9,
    )


def test_the_same_word_on_two_pages_keeps_one_identity():
    """One word => one entity (no duplicate identity)."""
    nodes, entities = link([], [_ent("ball", page=12), _ent("ball", page=22)])

    assert len(entities) == 1


def test_the_same_word_on_two_pages_keeps_both_pages():
    """But the entity must remember BOTH pages."""
    nodes, entities = link([], [_ent("ball", page=12), _ent("ball", page=22)])

    assert entities[0].page_numbers == (12, 22)


def test_a_word_on_one_page_has_one_page():
    nodes, entities = link([], [_ent("ball", page=12)])

    assert entities[0].page_numbers == (12,)


def test_the_pages_are_kept_in_reading_order():
    nodes, entities = link(
        [], [_ent("ball", page=22, ro=1), _ent("ball", page=12, ro=1)]
    )

    assert entities[0].page_numbers == (12, 22)


def test_a_different_word_is_not_merged():
    nodes, entities = link([], [_ent("ball", page=12), _ent("cat", page=12)])

    assert len(entities) == 2


def test_the_first_occurrence_keeps_its_own_page():
    """The primary page is the one the entity was first seen on."""
    nodes, entities = link([], [_ent("ball", page=12), _ent("ball", page=22)])

    assert entities[0].page_number == 12
