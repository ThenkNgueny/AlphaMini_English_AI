"""Single source-bound, read-only Wordlist enrichment contract.

Both explicit scoped vocabulary QA and Unit learning overview use the SAME
published Fuseki Wordlist (including same BookMap/PDF-image/source-SHA review
overlays). The physical Dataset must match the registered source graph.
No candidate can invent a headword or establish teacher-Gold approval.
"""
from __future__ import annotations


def source_bound_unit_candidates(profile:dict, reader, *,
                                 published:list[dict]|None=None,
                                 client=None) -> list[dict]:
    from .unit_wordlist_fuseki_reader_v1 import fetch_unit_words
    from .unit_wordlist_display_fallback_v1 import display_wordlist_values
    from .unit_glossary_image_review_v1 import image_reviewed_unit_wordlist
    from .unit_wordlist_p4_source_guard_v1 import merge_registered_reviewed_words
    from .unit_wordlist_image_meanings_v1 import apply_wordlist_image_meanings

    grade,volume,unit=(int(profile[key]) for key in ("grade","volume","unit"))
    book=reader.registered_source(grade,volume)
    source_graph="urn:alphamini:kb-v3:source:"+book.source_sha256
    if profile.get("source_graph")!=source_graph:
        raise ValueError("Wordlist source graph does not match registered book")
    if published is None:
        published=fetch_unit_words(profile,client=client)
    if not isinstance(published,list):
        raise ValueError("Wordlist source payload invalid")
    if not published:
        return []
    checked=image_reviewed_unit_wordlist(profile,reader,published)
    prepared=merge_registered_reviewed_words(
        display_wordlist_values(profile,published),checked,source_graph
    )
    short_reviews = [row for row in checked if len(str(row.get("word") or "")) == 1]
    if short_reviews:
        # Restore only proven missing short headwords to their printed Unit
        # order; do not reorder other published or image-reviewed entries.
        from .unit_lexical_facets_v1 import unit_wordlist_terms
        order = {row["word"].casefold(): i for i, row in
                 enumerate(unit_wordlist_terms(profile, maximum=250))}
        for reviewed in short_reviews:
            key = reviewed["word"].casefold()
            if key not in order or any(row["word"].casefold() == key for row in published):
                continue
            found = [i for i, row in enumerate(prepared) if row == reviewed]
            if len(found) == 1:
                row = prepared.pop(found[0])
                before = next((i for i, item in enumerate(prepared)
                               if item["word"].casefold() in order
                               and order[item["word"].casefold()] > order[key]), len(prepared))
                prepared.insert(before, row)
    enriched=apply_wordlist_image_meanings(profile,prepared,reader=reader)
    # Image reviews can ADD SHA/SourceBlock-anchored headwords after the first
    # display-time IPA reference pass. Reapply only the bundled, licensed
    # offline en-US CMUDict for such new rows. PDF-verified readings win.
    # This is dictionary reference, never independent teacher Gold.
    from .unit_wordlist_dictionary_recovery_v2 import add_verified_dictionary_reference
    from .unit_wordlist_lesson_context_v1 import apply_lesson_context_glosses
    from .unit_wordlist_source_meanings_v1 import apply_source_meaning_review
    contextual=apply_lesson_context_glosses(profile,enriched,reader)
    from .unit_wordlist_physical_ipa_v1 import apply_physical_ipa
    meanings=apply_source_meaning_review(profile,contextual,reader)
    from .unit_wordlist_ipa_final_v1 import apply_final_ipa
    printed=apply_physical_ipa(profile,meanings,reader)
    return add_verified_dictionary_reference(profile,apply_final_ipa(profile,printed,reader))


def visible_unit_wordlist(profile:dict, *,reader,maximum:int=250):
    """Unified student-facing Wordlist for Unit QA and pedagogical overviews.

    Proofs are exact physical SourceBlocks, not generated from the rendered
    Markdown and not from a cross-book general dictionary.
    """
    from .source_unit_vocabulary_v3 import verified_unit_vocabulary
    from .student_wordlist_visibility_v1 import visible_unit_wordlist as display
    section=verified_unit_vocabulary(
        profile,"Các từ vựng nào cần học?",reader=reader,maximum=maximum
    )
    if section is None:
        return None
    text,source=section
    if source:
        safe=display(text)
        if safe:
            return safe,source
    return section

