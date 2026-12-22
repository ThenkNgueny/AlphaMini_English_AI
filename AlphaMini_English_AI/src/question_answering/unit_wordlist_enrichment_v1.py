"""Single source-bound lexical enrichment API for Chat, RAG and Unit readers.

Select English headwords from the already verified Unit only. This function
never introduces a new word and never writes PDF, canonical, RDF or Fuseki.
It merges image-checked entries, exact-sense cross-book corroboration, and
individually validated cached LLM drafts.
"""
from __future__ import annotations

import os
import re

from .unit_vocab_display_v1 import (
    corrupted_headword, extract_source_meaning, valid_ipa,
)
from .unit_wordlist_reference_lexicon_v1 import source_correlated_words
from .unit_wordlist_attested_lexicon_v2 import attested_source_pair
from .unit_pronunciation_dictionary_v1 import cmudict_ipa
from .unit_wordlist_ocr_repair_shared_v1 import restored_glosses
from .unit_wordlist_llm_normalizer_v1 import normalized_vocabulary


def enrich_unit_words(
    profile: dict, candidates: list[dict], *,
    allow_inference: bool | None = None,
) -> list[dict]:
    """Return enriched COPY of each source-bound word, never invented words."""
    source_graph = str(profile.get("source_graph") or "")
    if not source_graph.startswith("urn:alphamini:kb-v3:source:"):
        return []
    selected = [
        row for row in candidates
        if (row.get("source") or {}).get("graph") == source_graph
        and not corrupted_headword(str(row.get("word") or ""), row, candidates)
    ]
    if allow_inference is None:
        allow_inference = os.environ.get("ALPHAMINI_UNIT_VOCAB_LLM", "0").lower() in (
            "1", "true", "yes", "on",
        )
    correlated = source_correlated_words(selected)
    ai = normalized_vocabulary(profile, selected, enabled=allow_inference)
    ocr_repairs = restored_glosses(profile, selected)
    results = []
    for entry in selected:
        word = str(entry.get("word") or "").strip()
        if not word:
            continue
        key = word.casefold()
        checked = entry.get("source_status") == "pdf_image_checked"
        meaning = extract_source_meaning(entry)
        ipa = valid_ipa(entry.get("ipa")) if checked else None
        source_kind = "pdf_image_checked" if checked else "printed_wordlist_ocr"
        draft_fields = []
        matched = correlated.get(key) or {}
        if matched:
            if not ipa and valid_ipa(matched.get("ipa")):
                ipa = matched["ipa"]
                source_kind = "same_sense_source_corroboration"
            if not meaning or not re.search(r"[À-ỹĐđ]", meaning):
                meaning = matched["meaning_vi"]
        attested = attested_source_pair(entry)
        if attested:
            if not ipa and valid_ipa(attested.get('ipa')):
                ipa = attested['ipa']
                source_kind = attested.get('ipa_provenance') or 'attested_source_wordlist_dictionary'
            if (not meaning or not re.search(r'[À-ỹĐđ]', meaning)) and attested.get('meaning_vi'):
                meaning = attested['meaning_vi']
        if not ipa:
            dictionary = cmudict_ipa(word)
            if valid_ipa(dictionary.get('ipa')):
                ipa = dictionary['ipa']
                source_kind = dictionary['ipa_provenance']
        repaired = ocr_repairs.get(key) or {}
        if repaired.get('meaning_vi') and not checked and not attested.get('meaning_vi'):
            meaning = repaired['meaning_vi']
            draft_fields.append('meaning_vi')
        suggested = ai.get(key) or {}
        if suggested.get("meaning_vi") and (
            not meaning or not re.search(r"[À-ỹĐđ]", meaning)
        ):
            meaning = suggested["meaning_vi"]
            draft_fields.append("meaning_vi")
        if not ipa and valid_ipa(suggested.get("ipa")):
            ipa = suggested["ipa"]
            draft_fields.append("ipa")
        results.append({
            **entry, "meaning_vi": meaning, "ipa": ipa,
            "reviewed_source_meaning_vi": (entry.get('meaning_vi') if checked else None),
            "reviewed_source_ipa": (valid_ipa(entry.get('ipa')) if checked else None),
            "lexical_origin": source_kind,
            "ai_draft_fields": draft_fields,
            "lexical_complete": bool(meaning and ipa),
        })
    return results
