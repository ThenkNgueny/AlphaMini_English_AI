"""Safety regressions for machine-only staged remediations."""
import pytest
from scripts.stage_p4_ai_review_candidates_20261229 import proposal_kind, indexed, source_key
from scripts.prioritize_wordlist_staging_20261229 import flags


def test_format_and_substantive_distinct():
    assert proposal_kind("Word", "word", "CORRECTION") == "OCR_FORMAT_ONLY"
    assert proposal_kind("/wᴈ:d/", "/wɜːd/", "CORRECTION") == "OCR_SUBSTANTIVE_CORRECTION"
    assert proposal_kind("ca sồ", "cửa sổ", "CORRECTION") == "OCR_SUBSTANTIVE_CORRECTION"


def test_nontext_is_quarantine_not_delete():
    assert proposal_kind("li", "", "NON_TEXT") == "QUARANTINE_NON_TEXT_REVIEW"
    with pytest.raises(ValueError, match="NON_TEXT"):
        proposal_kind("li", "unknown", "NON_TEXT")
    with pytest.raises(ValueError, match="INVALID_CORRECTION"):
        proposal_kind("same", "same", "CORRECTION")


def test_reject_duplicate_evidence_identity():
    with pytest.raises(ValueError, match="DUPLICATE_IDENTITY"):
        indexed([{"key":"a"},{"key":"a"}],lambda row:row["key"])
    assert source_key({"grade":"1","volume":"1","source_sha256":"s","page":"8","block_id":"b"}) == (1,1,"s",8,"b")


def test_wordlist_priority_does_not_claim_nearby_ocr_is_defect():
    row={"has_meaning":"1","has_ipa_or_exempt":"1","meaning_status":"pdf_visual_not_gold","ipa_status":"dictionary_reference_not_gold"}
    assert flags(row,False,True)[0] == "P1_STAGED_OCR_SAME_PAGE_TRIAGE"
    assert flags(row,True,True)[0] == "P0_STAGED_OCR_EXACT_SOURCEBLOCK"
    assert flags(row,False,False)[0] == "P2_DICTIONARY_IPA_NOT_TEXTBOOK"
    assert flags({**row,"has_meaning":"0"},False,False)[0] == "P0_INCOMPLETE_DISPLAY_PAIR"
