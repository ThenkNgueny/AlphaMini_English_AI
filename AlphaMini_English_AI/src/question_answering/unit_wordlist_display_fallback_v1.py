"""Display-only Wordlist OCR fallback confined to one registered Unit.

RDF and source Dataset remain untouched. The book/Unit source blocks are
already pinned by the caller. Prefer published IPA/meaning; when missing,
show the printed Wordlist's OCR cells, visibly marked OCR (not verified IPA).
"""
from __future__ import annotations

from .unit_lexical_facets_v1 import unit_wordlist_terms
from .unit_vocab_display_v1 import extract_source_meaning
from functools import lru_cache
import json
from pathlib import Path


@lru_cache(maxsize=1)
def _grade6_12_display_drafts() -> dict:
    """Read explicit scoped learner-facing draft ledger (never RDF gold)."""
    path = Path(__file__).with_name("wordlist_grades6_12_display_drafts_v1.json")
    if not path.is_file():
        return {}
    doc = json.loads(path.read_text(encoding="utf8"))
    if (doc.get("schema") != "wordlist-grades6-12-display-drafts-v1"
            or doc.get("status") != "AI_SUGGESTED_NOT_TEXTBOOK_VERIFIED"):
        return {}
    results = {}
    for field, key in (("meanings", "meaning_vi"), ("pronunciations", "ipa")):
        for item in doc.get(field, []):
            try:
                grade, unit = int(item["grade"]), int(item["unit"])
                word = " ".join(str(item["word"]).casefold().split())
                text = str(item[key]).strip()
            except (ValueError, TypeError, KeyError):
                continue
            if not (6 <= grade <= 12 and 1 <= unit <= 30
                    and 1 <= len(word) <= 75 and 1 <= len(text) <= 240):
                continue
            results.setdefault((grade, unit, word), {})[key] = text
    return results


@lru_cache(maxsize=1)
def _grade1_5_display_drafts() -> dict:
    """Unit/book-scoped suggestions for missing primary-level lexical data."""
    path = Path(__file__).with_name("wordlist_grades1_5_display_drafts_v1.json")
    if not path.is_file():
        return {}
    doc = json.loads(path.read_text(encoding="utf8"))
    if (doc.get("schema") != "wordlist-grades1-5-display-drafts-v1"
            or doc.get("status") != "AI_SUGGESTED_NOT_TEXTBOOK_VERIFIED"):
        return {}
    results = {}
    for entry in doc.get("entries", []):
        try:
            grade, volume, unit = (int(entry[k]) for k in ("grade", "volume", "unit"))
            word = " ".join(str(entry["word"]).casefold().split())
        except (KeyError, TypeError, ValueError):
            continue
        if not (1 <= grade <= 5 and 1 <= volume <= 2 and 1 <= unit <= 30
                and 1 <= len(word) <= 75):
            continue
        values = {}
        for field in ("meaning_vi", "ipa"):
            text = entry.get(field)
            if isinstance(text, str) and 1 <= len(text.strip()) <= 240:
                values[field] = text.strip()
        if entry.get("needs_ocr_repair") is True:
            values["needs_ocr_repair"] = True
        results[(grade, volume, unit, word)] = values
    return results


def display_wordlist_values(profile: dict, published: list[dict]) -> list[dict]:
    if not published:
        return published

    source_graph = str(profile.get("source_graph") or "")
    try:
        raw_rows = unit_wordlist_terms(profile, maximum=250)
    except (OSError, ValueError, TypeError, KeyError):
        return published

    keyed = {}
    for raw in raw_rows:
        if (raw.get("source") or {}).get("graph") != source_graph:
            continue
        word = " ".join(str(raw.get("word") or "").casefold().split())
        if not word:
            continue
        keyed.setdefault(word, []).append(raw)

    result = []
    for row in published:
        out = dict(row)
        word = " ".join(str(row.get("word") or "").casefold().split())
        choices = keyed.get(word, [])
        # Never select a different term or a row from another Unit/book.
        # Prefer its same page/block, but an unambiguous exact headword
        # in the same Unit is also acceptable as printed Wordlist support.
        source = row.get("source") or {}
        exact = [x for x in choices if (
            (x.get("source") or {}).get("page") == source.get("page")
            and (x.get("source") or {}).get("block") == source.get("block")
        )]
        choice = (exact[0] if len(exact) == 1 else
                  choices[0] if len(choices) == 1 else None)
        if choice:
            if not out.get("meaning_vi"):
                raw_meaning = extract_source_meaning(choice)
                if raw_meaning:
                    out["meaning_vi"] = raw_meaning
                    out["display_meaning_origin"] = "printed_wordlist_ocr"
            if not out.get("ipa"):
                raw_ipa = str(choice.get("wordlist_ipa_ocr") or "").strip()
                if raw_ipa and len(raw_ipa) <= 100:
                    out["ipa"] = raw_ipa
                    out["display_ipa_origin"] = "printed_wordlist_ocr"
        # Grades 1–5: primary books frequently have editorial vocab lists
        # without separate printed Wordlist IPA. Never invent IPA for OCR
        # accidentally joined headwords; flag for source repair instead.
        try:
            grade, volume, unit = (
                int(profile["grade"]), int(profile["volume"]), int(profile["unit"])
            )
        except (ValueError, TypeError, KeyError):
            grade, volume, unit = 0, 0, 0
        if 1 <= grade <= 5:
            suggestions = _grade1_5_display_drafts().get(
                (grade, volume, unit, word), {}
            )
            for field in ("meaning_vi", "ipa"):
                if not out.get(field) and suggestions.get(field):
                    out[field] = suggestions[field]
                    out[f"display_{'meaning' if field == 'meaning_vi' else 'ipa'}_origin"] = (
                        "ai_suggested_not_verified"
                    )
            if suggestions.get("needs_ocr_repair") and not out.get("ipa"):
                out["display_ocr_needs_repair"] = True
        # Grades 6–12 only: fill residual gaps with explicitly labelled
        # editorial drafts, never imply teacher/PDF verification or publish
        # them to Fuseki. Existing verified/OCR values always win.
        try:
            grade, unit = int(profile["grade"]), int(profile["unit"])
        except (ValueError, TypeError, KeyError):
            grade, unit = 0, 0
        if 6 <= grade <= 12:
            suggestions = _grade6_12_display_drafts().get((grade, unit, word), {})
            for field in ("meaning_vi", "ipa"):
                if not out.get(field) and suggestions.get(field):
                    out[field] = suggestions[field]
                    out[f"display_{'meaning' if field == 'meaning_vi' else 'ipa'}_origin"] = "ai_suggested_not_verified"
        result.append(out)
    # The original PDF Book map has 16 OCR-merged headwords. Expand only
    # the 16 page-verified entries, preserving graph/page/block provenance.
    from .wordlist_primary_pdf_splits_v1 import apply_pdf_bookmap_splits
    from .wordlist_proper_nouns_v1 import enforce_proper_noun_policy
    from .wordlist_vi_diacritics_restorations_v1 import restore_vietnamese_meanings
    from .wordlist_vi_pending_source_resolution_v1 import recover_from_printed_wordlist
    enriched = enforce_proper_noun_policy(
        profile,
        recover_from_printed_wordlist(
            profile, restore_vietnamese_meanings(profile, apply_pdf_bookmap_splits(profile, result))
        )
    )
    # The original scanned Wordlist can recover OCR-damaged IPA/meaning
    # only when a SHA-pinned PDF image and exact SourceBlock review exist.
    # This is an optional display overlay, never a Fuseki/RDF write.
    from .unit_wordlist_pdf_visual_overlay_v2 import apply_pdf_visual_wordlist_overlay
    visual = apply_pdf_visual_wordlist_overlay(profile, enriched)
    from .unit_wordlist_source_visual_bridge_20261215 import apply_visual_source_crosswalk
    visual = apply_visual_source_crosswalk(profile, visual)
    # Last-resort independent en-US pronunciation reference. Always AFTER
    # exact PDF image repairs so a dictionary cannot overwrite a reviewed
    # textbook reading. No new RDF assertions and no word/Unit mappings.
    from .unit_wordlist_dictionary_recovery_v2 import add_verified_dictionary_reference
    # Enforce exact-book name exemptions after visual and dictionary overlays.
    return enforce_proper_noun_policy(profile, add_verified_dictionary_reference(profile, visual))
