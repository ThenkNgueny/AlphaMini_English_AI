"""SPARQL COUNT aggregate is one binding row, not an item list of size 1."""
from src.question_answering.verification import _count_is_supported


def test_verified_sparql_count_uses_aggregate_literal():
    assert _count_is_supported(20,[{"n":"20"}],"Khối 3 có 20 Unit.")
    assert _count_is_supported(0,[{"n":"0"}],"Khối 3 có 0 Unit.")


def test_wrong_aggregate_claim_still_fails_verifier():
    assert not _count_is_supported(21,[{"n":"20"}],"Khối 3 có 21 Unit.")
    assert not _count_is_supported(20,[{"n":"1"}],"Khối 3 có 20 Unit.")


def test_unrelated_numeric_literal_cannot_be_used_as_count():
    assert not _count_is_supported(20,[{"label":"20 Unit"}],"Khối 3 có 20 Unit.")
    assert not _count_is_supported(20,[{"n":"20","label":"uncertain"}],"Khối 3 có 20 Unit.")
