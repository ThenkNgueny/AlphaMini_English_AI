"""Source-block collision regression for incremental reviewed sense linking."""
import pytest

from src.mapping.incremental_senses import SenseOccurrence, compare_to_existing


def occurrence(sense="volume", block="b1", label="book"):
    return SenseOccurrence(
        dataset_id="ds-example", block_id=block, label=label,
        pos="NOUN", sense_id=sense,
        source_block_uri=f"urn:alphamini:source:hash:block:{block}",
    )


def test_reupload_same_source_same_review_is_idempotent():
    original = occurrence()
    result = compare_to_existing([original], [original, original])
    assert not result.matches and result.duplicates_skipped == 2


def test_reupload_same_source_changed_sense_fails_closed():
    with pytest.raises(ValueError, match="needs migration"):
        compare_to_existing([occurrence()], [occurrence("publication")])


def test_reupload_same_source_changed_label_fails_closed():
    with pytest.raises(ValueError, match="needs migration"):
        compare_to_existing([occurrence()], [occurrence(label="books")])


def test_conflicting_annotations_inside_incoming_batch_fail_closed():
    first = occurrence(block="b2")
    altered = occurrence("publication", block="b2")
    with pytest.raises(ValueError, match="needs migration"):
        compare_to_existing([], [first, altered])


def test_duplicate_existing_reviewed_source_conflict_rejected():
    with pytest.raises(ValueError, match="conflicting existing"):
        compare_to_existing([occurrence(), occurrence("publication")], [])
