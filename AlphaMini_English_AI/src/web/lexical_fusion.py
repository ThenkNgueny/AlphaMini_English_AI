"""Evidence-gated lexical enrichment for the KB + RAG Chat answer.

Only image-compared Wordlist rows from the same registered KB source may
contribute meaning or IPA. No embeddings, OCR guesses, or model generation.
"""
from __future__ import annotations

import re
from typing import Any

_LEXICAL_KB_INTENTS = frozenset({
    "GET_WORD_ENTRY", "GET_WORD_MEANING", "GET_WORD_PRONUNCIATION",
    "GET_VOCAB", "GET_VOCAB_MEANING", "GET_VOCAB_PRONUNCIATION",
})


def eligible_lexical_intent(kb_intent: str | None, rag_intent: str | None) -> bool:
    return (kb_intent in _LEXICAL_KB_INTENTS
            and rag_intent in {"vocabulary", "unit_vocabulary"})


def _normalized(value: str) -> str:
    return " ".join(value.casefold().split())


def _validate_source_rows(
    rag: Any, *, question: str, kb_evidence: list[dict],
) -> tuple[list[dict], str]:
    from src.question_answering.entity_linker import link_entities

    entities = link_entities(question)
    if len(entities.grades) != 1 or len(entities.units) != 1:
        return [], "lexical_scope_missing"
    if len(entities.volumes) > 1:
        return [], "lexical_scope_ambiguous"

    # A KB graph, when explicitly returned by the QA branch, must not
    # be replaced by a different registered physical PDF.
    kb_graphs = {
        str(raw.get("graph") or raw.get("source_graph"))
        for evidence in kb_evidence
        for raw in [evidence.get("raw") or {}]
        if str(raw.get("graph") or raw.get("source_graph") or "").startswith(
            "urn:alphamini:kb-v3:source:"
        )
    }
    rows = getattr(rag, "sources", None) or []
    if not rows:
        return [], "no_rag_evidence"
    scope = None
    validated = []
    for source in rows:
        sha = str(source.get("source_sha256") or "")
        graph = str(source.get("source_graph") or "")
        blocks = source.get("source_block_ids") or []
        if not (
            source.get("source_type") == "kb_canonical_source_block"
            and source.get("evidence_role") == "glossary_image_checked_not_teacher_approved"
            and source.get("verification_status") == "kb_canonical_text_not_teacher_approved"
            and source.get("lexical_verification") in (None, "pdf_image_checked")
            and len(sha) == 64
            and graph == "urn:alphamini:kb-v3:source:" + sha
            and source.get("document_id") == "ds-" + sha[:16]
            and isinstance(blocks, list) and bool(blocks)
            and all(isinstance(block, str) and block for block in blocks)
            and source.get("english") and source.get("vietnamese")
            and isinstance(source.get("pdf_page"), int) and source["pdf_page"] > 0
        ):
            return [], "lexical_provenance_invalid"

        here = (
            source.get("grade"), source.get("volume"),
            source.get("unit_number"), graph,
        )
        if scope is not None and here != scope:
            return [], "lexical_mixed_source"
        scope = here
        if source.get("grade") != entities.grades[0] or (
            source.get("unit_number") != entities.units[0]
        ):
            return [], "lexical_scope_mismatch"
        if entities.volumes and source.get("volume") != entities.volumes[0]:
            return [], "lexical_volume_mismatch"
        if kb_graphs and graph not in kb_graphs:
            return [], "lexical_kb_graph_mismatch"
        validated.append(source)
    return validated, "validated"


def _hide_unchecked_ocr_fields(answer: str) -> tuple[str, int]:
    """Hide only explicitly unverified OCR fields when checked Wordlist wins.

    Do not touch verified KB citations, source locations, or ordinary facts.
    """
    lines = answer.splitlines()
    if not any(
        re.search(r"phiên\s+âm\s+OCR.*chưa\s+đối\s+chiếu", line, re.I)
        for line in lines
    ):
        return answer, 0
    kept = []
    removed = 0
    for line in lines:
        if re.match(r"^\s*(?:nghĩa\s+tiếng\s+việt\s*:|phiên\s+âm\s+OCR[^:\n]{0,100}:)", line, re.I):
            removed += 1
        else:
            kept.append(line)
    if removed:
        kept.append(
            "*Đã ẩn nghĩa/phiên âm OCR chưa đối chiếu để tránh nhầm lẫn; "
            "xem mục Wordlist đối chiếu ảnh phía dưới.*"
        )
    return "\n".join(kept), removed


def append_checked_lexical(
    original: str, rag: Any, *, question: str,
    kb_evidence: list[dict],
) -> tuple[str, dict]:
    """Append only lexical fields missing from the original KB response.

    Preserve the KB text and never claim image checking is teacher approval.
    Provenance remains available as typed telemetry and source evidence.
    """
    sources, status = _validate_source_rows(
        rag, question=question, kb_evidence=kb_evidence,
    )
    telemetry: dict = {
        "mode": "kb_primary_rag_verified_additions",
        "status": status, "additions": [],
    }
    if not sources:
        return original, telemetry

    # A direct KB lexical response can still contain OCR drafts with a
    # corrupted meaning/IPA. Keep the KB's provenance but do not present
    # those drafts alongside a checked, conflicting Wordlist entry.
    checked_original, suppressed_ocr = (
        _hide_unchecked_ocr_fields(original)
        if getattr(rag, "intent", None) == "vocabulary"
        else (original, 0)
    )
    telemetry["suppressed_ocr_fields"] = suppressed_ocr
    original_fold = _normalized(checked_original)
    added = []
    seen: set[tuple[str, str, str]] = set()
    for source in sources:
        word = str(source["english"]).strip()
        meaning = str(source["vietnamese"]).strip()
        ipa = str(source.get("ipa") or "").strip()
        key = (_normalized(word), _normalized(meaning), ipa)
        if key in seen:
            continue
        seen.add(key)
        word_present = _normalized(word) in original_fold
        add_meaning = not (word_present and _normalized(meaning) in original_fold)
        add_ipa = bool(ipa and not (word_present and ipa in checked_original))
        if not add_meaning and not add_ipa:
            continue
        line = f"- **{word}**"
        if add_meaning:
            line += f" — {meaning}"
        if add_ipa:
            line += f" — {ipa}"
        if not ipa:
            line += " — *(IPA chưa đối chiếu)*"
        line += (
            f" *(Wordlist PDF {source['pdf_page']}, "
            "đối chiếu ảnh; chưa nghiệm thu giáo viên)*"
        )
        added.append({
            "word": word, "meaning_added": add_meaning, "ipa_added": add_ipa,
            "source_graph": source["source_graph"],
            "source_block_ids": list(source["source_block_ids"]),
            "pdf_page": source["pdf_page"], "line": line,
        })
    telemetry["additions"] = added
    if not added:
        telemetry["status"] = "lexical_already_covered"
        return checked_original, telemetry

    supplement = "**Bổ sung từ Wordlist có nguồn:**\n" + "\n".join(
        record["line"] for record in added
    )
    if (getattr(rag, "warnings", None)
            and "unit_wordlist_pending_image_review" in rag.warnings):
        supplement += (
            "\n*Một số mục Wordlist còn cần đối chiếu, "
            "không coi đây là toàn bộ từ vựng của Unit.*"
        )
    telemetry["status"] = "lexical_added"
    return checked_original.rstrip() + "\n\n" + supplement, telemetry
