"""Evidence-bound restoration of Vietnamese Wordlist glosses lost by PDF OCR.

Never infer accents from an accent-free string alone: e.g. 'ma' has
multiple possible Vietnamese meanings. Only an exact book/Unit/source-block/
headword + observed OCR value can be replaced using a separately recorded
PDF image transcription or an identical sense from another source-backed book.

This is *not* human teacher approval; source/canonical PDFs stay untouched.
"""
from __future__ import annotations

from functools import lru_cache
import json
import re
import unicodedata
from pathlib import Path
from .unit_vocab_display_v1 import _fold

FILENAME = "wordlist_vi_diacritics_restorations_v1.json"
KINDS = {
    "MODEL_VISUAL_ORIGINAL_PDF_TRANSCRIPTION_NOT_HUMAN_GOLD":
        "pdf_visual_model_transcription_not_human_approved",
    "SAME_HEADWORD_EXACT_DIACRITIC_FOLD_MATCH_OTHER_REGISTERED_PDF_NOT_GOLD":
        "source_crossbook_same_sense_not_human_approved",
}


def _key(identity: dict) -> tuple:
    return (
        str(identity["source_sha256"]).lower(),
        int(identity["grade"]), int(identity["volume"]), int(identity["unit"]),
        int(identity["source_page"]), str(identity["source_block"]),
        " ".join(str(identity["word"]).casefold().split()),
    )


@lru_cache(maxsize=1)
def restoration_index() -> dict:
    path = Path(__file__).with_name(FILENAME)
    payload = json.loads(path.read_text(encoding="utf8"))
    if (payload.get("schema") != "wordlist-vi-meaning-restoration-source-bound-v1"
            or payload.get("status") != "PDF_MODEL_VISUAL_OR_CROSSBOOK_CORROBORATED_NOT_HUMAN_APPROVED"):
        raise ValueError("Vietnamese Wordlist meaning restoration policy mismatch")
    index = {}
    for row in payload["entries"]:
        key = _key(row["target"])
        original = row["observed_meaning_vi"]
        restored = row["restored_meaning_vi"]
        kind = row["evidence_kind"]
        if (key in index or len(key[0]) != 64 or not original or not restored
                or original == restored or kind not in KINDS):
            raise ValueError("Broken Vietnamese meaning restoration evidence")
        if kind.startswith("SAME_HEADWORD"):
            # No arbitrary translation substitutions from another book:
            # only exactly identical English word and diacritic-stripped sense.
            evidence = row["evidence"]
            same_source_row=(
                evidence["other_pdf_sha256"] == key[0]
                and int(evidence["other_grade"]) == key[1]
                and int(evidence["other_volume"]) == key[2]
                and int(evidence["other_unit"]) == key[3]
                and int(evidence["other_page"]) == key[4]
                and evidence["other_block"] == key[5]
            )
            if (same_source_row
                    or _fold(original).strip() != _fold(restored).strip()
                    or _fold(restored) != _fold(evidence["other_meaning_vi"])):
                raise ValueError("Cross-book meaning is not same sense and separate PDF")
        else:
            evidence = row["evidence"]
            if (evidence["pdf_sha256"] != key[0]
                    or evidence["pdf_page"] != key[4]
                    or not evidence.get("render_sha256")):
                raise ValueError("PDF image evidence is not source bound")
        index[key] = row
    if len(index) != payload["entry_count"]:
        raise ValueError("Restoration ledger count mismatch")
    return index


def _matches_recorded_printed_value(value: str, recorded: str) -> bool:
    # This compares two Vietnamese glosses only AFTER exact source identity
    # matched a reviewed ledger row. Never fold all Vietnamese accents here.
    def normal(s: str) -> str:
        return re.sub(r"\bkhỏe\b", "khoẻ", unicodedata.normalize("NFC", " ".join(s.split())))

    value, recorded = normal(value), normal(recorded)
    if value == recorded:
        return bool(recorded)
    # The parentheses in the recorded printed gloss make this classifier
    # optional; do not discard unparenthesized or other meaningful words.
    return recorded.startswith("(con) ") and value == recorded.removeprefix("(con) ")


def restore_vietnamese_meanings(profile: dict, rows: list[dict]) -> list[dict]:
    source_graph = str(profile.get("source_graph") or "")
    sha = source_graph.removeprefix("urn:alphamini:kb-v3:source:")
    result = []
    for row in rows:
        out = dict(row)
        try:
            source = row["source"]
            key = (sha, int(profile["grade"]), int(profile["volume"]),
                   int(profile["unit"]), int(source["page"]),
                   str(source["block"]),
                   " ".join(str(row["word"]).casefold().split()))
            entry = restoration_index().get(key) if (
                source_graph.startswith("urn:alphamini:kb-v3:source:")
                and source.get("graph") == source_graph) else None
            # If a machine draft previously replaced the original OCR cell,
            # the source-linked OCR must STILL match the exact original value
            # recorded in the visual evidence. Never match by headword only.
            published = str(out.get("meaning_vi") or "").strip()
            observed = entry["observed_meaning_vi"] if entry else ""
            machine_draft = (
                "meaning_vi" in (out.get("ai_draft_fields") or [])
                or out.get("meaning_origin") == "ai_draft_not_gold"
            )
            original_ocr = str(out.get("wordlist_meaning_ocr") or "").strip()
            matched = published == observed or (
                machine_draft and original_ocr == observed
            ) or (
                entry is not None
                and original_ocr == observed
                and entry["evidence_kind"].startswith("MODEL_VISUAL")
                and _matches_recorded_printed_value(published, entry["restored_meaning_vi"])
            )
            if (entry and matched
                    and str(out.get("meaning_origin") or "") != "human_reviewed_source_evidence"
                    and str(out.get("verification_status") or "") != "HUMAN_REVIEWED_WITH_EVIDENCE"):
                out["meaning_vi"] = entry["restored_meaning_vi"]
                out["display_meaning_origin"] = KINDS[entry["evidence_kind"]]
                out["meaning_restoration_evidence"] = entry["evidence_kind"]
        except (KeyError, TypeError, ValueError):
            # Never affect unrelated units/books/rows.
            pass
        result.append(out)
    return result
