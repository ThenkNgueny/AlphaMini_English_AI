"""Source-first learner display policy for registered per-Unit Wordlists.

Do not silently promote OCR strings such as accent-damaged Vietnamese glosses
to taught facts. Existing SHA/page/SourceBlock visual reviews outrank raw OCR.
Unknown cells remain an explicit review task, never a guessed translation.
Original PDFs, RDF assertions and Fuseki remain untouched.
"""
from __future__ import annotations

from .unit_student_presentation_v5 import meaningful_gloss
from .unit_vocab_display_v1 import valid_ipa

_UNVERIFIED = {"source_wordlist_ocr", "printed_wordlist_ocr",
               "ai_suggested_not_verified", "ai_draft_not_gold",
               "unreviewed_wordlist_ocr"}
# Other non-Gold source-image transcriptions remain visibly labelled outside
# this formatter; they are not human/teacher Gold.
_REFERENCED_IMAGE = {
    "pdf_glossary_visual_source_not_teacher_approved",
    "pdf_visual_model_transcription_not_human_approved",
    "source_crossbook_same_sense_not_human_approved",
    "same_book_wordlist_visual_source_not_teacher_approved",
    "pdf_wordlist_visual_transcription_not_teacher_gold",
    "pdf_context_visual_checked_not_gold",
}
_DICTIONARY = {"cmudict_0_7b_en_us", "cmudict_0_7b_en_us_external_reference_not_gold"}

# Reject visually corrupt OCR glyphs before producing a learner-facing gloss.
# This guard does NOT guess a Vietnamese accent or rewrite the source text.
# Legitimate Latin loan words remain allowed; suspicious extra accented letters
# are a review request, not evidence of a valid original PDF transcription.
_VI_ALPHABET = set(
    "abcdefghijklmnopqrstuvwxyz"
    "àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệ"
    "ìíỉĩịòóỏõọôồốổỗộơờớởỡợ"
    "ùúủũụưừứửữựỳýỷỹỵđ"
)


def _reviewable_vietnamese_gloss(value: str | None) -> bool:
    text = str(value or "").lower()
    return bool(text.strip()) and not any(
        char.isalpha() and char not in _VI_ALPHABET for char in text
    )



def merge_registered_reviewed_words(base: list[dict], reviewed: list[dict],
                                    source_graph: str) -> list[dict]:
    """Never let a partial PDF image review discard other registered headwords.

    Only the exact same registered source identity may enhance a published
    entry. New physically image-anchored entries can be added, not silently
    substituted by a lookalike English headword from another book.
    """
    merged = [dict(x) for x in base]
    by_identity = {}
    for i, item in enumerate(merged):
        src = item.get("source") or {}
        identity = (str(item.get("word") or "").casefold(),
                    src.get("graph"), src.get("page"), src.get("block"))
        by_identity.setdefault(identity, []).append(i)
    for item in reviewed:
        source = item.get("source") or {}
        if source.get("graph") != source_graph or not source.get("page") or not source.get("block"):
            continue
        identity = (str(item.get("word") or "").casefold(),
                    source["graph"], source["page"], source["block"])
        choices = by_identity.get(identity, [])
        if len(choices) == 1:
            original = merged[choices[0]]
            # Only a source-image annotation can replace a raw OCR field.
            vi_source = (original.get("display_meaning_origin")
                         or original.get("meaning_origin"))
            if vi_source in _UNVERIFIED or not original.get("meaning_vi"):
                original["meaning_vi"] = item.get("meaning_vi")
                original["display_meaning_origin"] = item.get("display_meaning_origin")
            if (not valid_ipa(original.get("ipa")) and valid_ipa(item.get("ipa"))):
                original["ipa"] = item.get("ipa")
                original["display_ipa_origin"] = item.get("display_ipa_origin")
            original["pdf_visual_review_source"] = True
        elif not choices:
            merged.append(dict(item))
            by_identity[identity] = [len(merged)-1]
    return merged


def learner_meaning(item: dict) -> tuple[str | None, str]:
    origin = str(item.get("display_meaning_origin")
                 or item.get("meaning_origin") or "")
    if origin in _UNVERIFIED:
        # A second, independently attested PDF Wordlist can corroborate the
        # EXACT same source sense, including its Vietnamese diacritics. This
        # is not a spelling guess and is still not teacher-reviewed Gold.
        if origin == "source_wordlist_ocr":
            from .unit_wordlist_attested_lexicon_v2 import attested_source_pair
            from .unit_vocab_display_v1 import _fold
            attested = attested_source_pair(item)
            candidate = meaningful_gloss(attested.get("meaning_vi"))
            raw = meaningful_gloss(item.get("meaning_vi"))
            if (candidate and raw
                and attested.get("meaning_provenance") == "exact_sense_source_wordlist"
                and _fold(raw) == _fold(candidate)
                and attested.get("reference_sources")):
                if _reviewable_vietnamese_gloss(candidate):
                    return candidate, "source_correlated_not_gold"
                return None, "ocr_unicode_review_required"
        return None, "unverified_ocr_or_ai"
    if item.get("meaning_vi") and not _reviewable_vietnamese_gloss(item.get("meaning_vi")):
        return None, "ocr_unicode_review_required"
    meaning = meaningful_gloss(item.get("meaning_vi"))
    if not meaning:
        return None, "missing"
    if not _reviewable_vietnamese_gloss(meaning):
        return None, "ocr_unicode_review_required"
    return meaning, "pdf_visual_not_gold" if origin in _REFERENCED_IMAGE else "source_bound"


def learner_ipa(item: dict) -> tuple[str | None, str]:
    if item.get("ipa_required") is False:
        return None, "not_required"
    origin = str(item.get("display_ipa_origin")
                 or item.get("lexical_origin") or "")
    if origin in _UNVERIFIED or item.get("display_ocr_needs_repair"):
        return None, "unverified_ocr_or_ai"
    ipa = valid_ipa(item.get("ipa"))
    if not ipa:
        return None, "missing"
    if origin == "espeak_ng_en_gb_rp_reviewed_reference_not_gold":
        return ipa, "pronunciation_reference_not_gold"
    return ipa, "dictionary_reference_not_gold" if origin in _DICTIONARY else (
        "pdf_visual_not_gold" if origin in _REFERENCED_IMAGE else "source_bound"
    )
