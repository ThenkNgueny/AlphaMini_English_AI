"""Already-restored glosses still require exactly the same approved source identity."""
import pytest

from src.question_answering.wordlist_vi_diacritics_restorations_v1 import (
    _matches_recorded_printed_value,
    restoration_index,
    restore_vietnamese_meanings,
)


@pytest.mark.parametrize("current, printed, expected", [
    ("khỏe mạnh, lành mạnh", "khoẻ mạnh, lành mạnh", True),
    ("con bọ", "con bọ", True),
    ("vi rút", "(con) vi rút", True),
    ("ma", "má", False),
    ("sức khỏe", "khỏe mạnh", False),
    ("chó", "chó (con vật)", False),
    ("", "", False),
])
def test_printed_equivalence_is_narrow(current, printed, expected):
    assert _matches_recorded_printed_value(current, printed) is expected


def test_printed_equivalence_does_not_cross_source_boundaries():
    (sha, grade, volume, unit, page, block, _), evidence = next(
        (key, value) for key, value in restoration_index().items()
        if key[1:4] == (7, 1, 2) and key[-1] == "healthy"
    )
    graph = "urn:alphamini:kb-v3:source:" + sha
    profile = {"source_graph": graph, "grade": grade, "volume": volume, "unit": unit}
    row = {"word": "healthy", "meaning_vi": "khỏe mạnh, lành mạnh",
           "wordlist_meaning_ocr": evidence["observed_meaning_vi"],
           "source": {"graph": graph, "page": page, "block": block}}

    result = restore_vietnamese_meanings(profile, [row])[0]
    assert result["meaning_vi"] == evidence["restored_meaning_vi"]
    assert result["display_meaning_origin"] == "pdf_visual_model_transcription_not_human_approved"

    wrong = dict(row, source=dict(row["source"], block="unrelated-block"))
    assert restore_vietnamese_meanings(profile, [wrong]) == [wrong]
    no_ocr_proof = dict(row, wordlist_meaning_ocr="unrelated")
    assert restore_vietnamese_meanings(profile, [no_ocr_proof]) == [no_ocr_proof]
    human = dict(row, meaning_origin="human_reviewed_source_evidence")
    assert restore_vietnamese_meanings(profile, [human]) == [human]
