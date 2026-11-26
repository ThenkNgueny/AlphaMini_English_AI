"""Regression: same surface is a candidate, never automatic RDF identity."""
from src.mapping.semantic_identity import IdentityDecision as D, IdentityEvidence, decide_identity


def item(**kwargs):
    return IdentityEvidence(**({"kind": "lexical_entry", "label": "can", "source_block_id": "block-a"} | kwargs))


def test_same_word_different_pos_or_sense_never_merges():
    assert decide_identity(item(pos="NOUN", sense_id="container"),
                           item(pos="VERB", sense_id="ability")) == D.NO_MATCH
    assert decide_identity(item(pos="NOUN", sense_id="container"),
                           item(pos="NOUN", sense_id="ability")) == D.NO_MATCH


def test_ambiguous_candidate_stays_unknown_even_with_identical_surface():
    assert decide_identity(item(), item(source_block_id="other")) == D.UNKNOWN


def test_reviewed_sense_matches_without_merging_mentions():
    assert decide_identity(item(pos="NOUN", sense_id="container"),
                           item(pos="NOUN", sense_id="container")) == D.MATCH
    assert decide_identity(item(pos="NOUN", sense_id="container"),
                           item(pos="NOUN")) == D.UNKNOWN
    assert decide_identity(item(pos="NOUN"), item(pos="NOUN")) == D.UNKNOWN


def test_structural_identity_requires_book_and_parent():
    def lesson(book=None, parent=None):
        return IdentityEvidence("structure", "Lesson 1", "source-block", book_id=book, parent_id=parent)
    assert decide_identity(lesson("G1", "U15"), lesson("G5", "U20")) == D.NO_MATCH
    assert decide_identity(lesson("G1", "U15"), lesson("G1", "U16")) == D.NO_MATCH
    assert decide_identity(lesson("G1", "U15"), lesson("G1", "U15")) == D.MATCH
    assert decide_identity(lesson(), lesson()) == D.UNKNOWN
