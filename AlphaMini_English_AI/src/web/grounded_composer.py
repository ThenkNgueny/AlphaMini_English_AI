"""Compose one evidence-backed answer from KB facts plus relevant RAG passages.

The KB answer remains authoritative. RAG adds only legible, non-duplicate
source-quoted textbook examples with matching grade/volume/unit and SHA graph.
No language model creates text facts; OCR-joined fragments are rejected.
"""
from __future__ import annotations

import re
from typing import Any


_UNIT_OVERVIEW = frozenset({
    "GET_UNIT_INFO", "GET_UNIT_CONTENT", "GET_TOPIC", "GET_CONTENT",
    "unit_overview", "curriculum",
})
_NOT_EXAMPLES = re.compile(
    r"(?i)^(?:listen|look|read|write|talk|draw|tick|point|say|match|"
    r"circle|repeat|track|unit|lesson|let['’]?s|ask and|answer|"
    r"complete|choose|fill|scan|page|exercise|activity|"
    r"colour|color|practice|sing|chant|work|discuss|prepare|present|"
    r"use the|work in|compare|collect|put|find|talk about|"
    r"make|check|pair|group)\b"
)
_SENTENCE = re.compile(
    r"^[A-Z][A-Za-z\s,'’!?\-]+[.!?]$"
)
_VERB_OR_CONTRACTION = re.compile(
    r"\b(?:am|are|is|was|were|have|has|had|do|does|did|"
    r"can|could|will|would|shall|should|may|might|must|"
    r"speak|speaks|spoke|learn|learns|learned|learnt|"
    r"study|studies|studied|talk|talks|said|says|"
    r"know|knows|write|writes|read|reads|"
    r"like|likes|want|wants|need|needs|"
    r"find|finds|make|makes|go|goes|went|"
    r"live|lives|called|mean|means|include|includes|"
    r"there's|that's|it's|i'm|you're|we're|they're|"
    r"i've|we've|don't|doesn't|can't|won't)\b",
    re.I,
)
_SHORT_SPEECH = re.compile(
    r"(?i)^(?:hi|hello|hey|thank you|goodbye|bye)(?:,\s*[A-Z][a-z]+)?[.!]$"
)
_UNIT_NAME = re.compile(
    r"\bUnit\s*(\d+)\s*[—–-]\s*([^:\n]{2,70})", re.I,
)
_KB_SOURCE = re.compile(
    r"\*Nguồn:\s*trang\s*PDF\b", re.I,
)


def _plain(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold().replace("’", "'")


def _safe_textbook_line(line: str) -> str | None:
    """Only complete clean lines; never splice a sentence from broken OCR."""
    text = line.strip().strip("“”\"")
    # The publisher may label listening alternatives 'a. ...', 'b. ...'.
    text = re.sub(r"^[a-cA-C]\.\s+", "", text)
    if not 7 <= len(text) <= 88 or not _SENTENCE.fullmatch(text):
        return None
    if _NOT_EXAMPLES.match(text):
        return None
    if re.search(r"\s{2,}|[a-z][A-Z]|\d|\s[,.!?]", text):
        return None
    # Reject mixed instruction/option fragments masquerading as one sentence.
    if text.count(".") + text.count("?") + text.count("!") != 1:
        return None
    words = text.split()
    if len(words) > 14 or len(words) < 2:
        return None
    # A noun heading such as "The three circles of World Englishes." or
    # joined OCR token "Englishvocabularynow." must not be presented as an
    # authentic sample sentence. Only a complete, source-quoted utterance is
    # eligible. This check is deliberately conservative: false negatives are
    # safer than inserting noisy textbook fragments in a student's answer.
    if not (_VERB_OR_CONTRACTION.search(text) or _SHORT_SPEECH.fullmatch(text)):
        return None
    return text


def select_rag_examples(
    rag: Any, *, kb_answer: str = "", kb_evidence: list[dict] | None = None,
    limit: int = 3,
) -> tuple[list[dict], str]:
    """Return only RAG quotes matching verified KB scope (when supplied)."""
    if not rag or rag.status != "answered" or not rag.sources:
        return [], "no_rag_evidence"
    kb_evidence = kb_evidence or []
    # When combining KB+RAG, the exact source graph in the KB evidence is
    # necessary; matching only 'Grade 3 / Unit 3' is not reliable enough.
    allowed_graphs = {
        str(row.get("raw", {}).get("graph", ""))
        for row in kb_evidence
        if row.get("raw", {}).get("source_type") == "verified_source_block"
        and str(row.get("raw", {}).get("graph", "")).startswith(
            "urn:alphamini:kb-v3:source:"
        )
    }
    combined = bool(kb_answer)
    if combined and not allowed_graphs:
        return [], "no_matching_kb_source"
    # RAG ranking is not proof of Unit identity. The exact identity comes
    # from KB evidence and is checked before selecting any RAG candidate.
    kb_unit_scope = set()
    for item in kb_evidence:
        raw = item.get("raw", {})
        if raw.get("source_type") != "verified_source_block":
            continue
        try:
            key = (
                str(raw["graph"]), int(raw["grade"]), int(raw["volume"]),
                int(raw["unit_number"]),
            )
        except (KeyError, ValueError, TypeError):
            continue
        if key[0] in allowed_graphs:
            kb_unit_scope.add(key)
    used = set()
    results: list[dict] = []
    scope: tuple[Any, Any, Any, str] | None = None
    page_counts: dict[int, int] = {}
    for source in rag.sources:
        if (source.get("source_type") != "kb_canonical_source_block"
                or source.get("verification_status")
                    != "kb_canonical_text_not_teacher_approved"
                or not source.get("source_block_ids")
                or not source.get("source_sha256")):
            continue
        graph = str(source.get("source_graph") or "")
        if graph != "urn:alphamini:kb-v3:source:" + str(source["source_sha256"]):
            continue
        # A wrong top-ranked RAG hit must not lock the answer to a wrong
        # book/Unit and suppress the later correct grounded passage.
        if combined and graph not in allowed_graphs:
            continue
        try:
            grade = int(source["grade"])
            volume = int(source["volume"])
            unit = int(source["unit_number"])
            page = int(source["pdf_page"])
        except (KeyError, TypeError, ValueError):
            continue
        if combined and kb_unit_scope and (graph, grade, volume, unit) not in kb_unit_scope:
            continue
        current = (grade, volume, unit, graph)
        if scope is None:
            scope = current
        elif scope != current:
            continue
        if page_counts.get(page, 0) >= 2:
            continue
        for line in str(source.get("excerpt", "")).splitlines():
            sentence = _safe_textbook_line(line)
            if not sentence:
                continue
            key = _plain(sentence)
            # Dedupe against the *displayed answer*. A sentence already
            # present in an internal KB row may still be useful when RAG
            # selects it as a grounded example for the user.
            if key in used or key in _plain(kb_answer):
                continue
            used.add(key)
            results.append({
                "quote": sentence, "page": page,
                "citation": source.get("citation", ""),
                "source_graph": graph,
                "source_block_ids": list(source["source_block_ids"]),
            })
            page_counts[page] = page_counts.get(page, 0) + 1
            break  # prioritize separate source pages before more sentences
        if len(results) >= limit:
            break
    # If there is one source page, at most 1 example is safer than overfitting.
    return results, "added" if results else "no_new_clean_examples"


def _example_lines(examples: list[dict]) -> str:
    return "\n".join(
        f'- “{e["quote"]}” *(trang PDF {e["page"]})*'
        for e in examples
    )


def _insert_examples(kb_answer: str, examples: list[dict]) -> str:
    if not examples:
        return kb_answer
    supplement = "**Ví dụ bổ sung từ nội dung sách:**\n" + _example_lines(examples)
    lines = kb_answer.splitlines()
    # Keep RAG examples alongside the verified grammar/sentences, not under
    # a competing 'RAG' answer heading or in the bibliographic source footer.
    for i, line in enumerate(lines):
        if line.strip().startswith("**Kỹ năng thực hành:**"):
            return "\n".join(lines[:i] + [supplement] + lines[i:])
    for i, line in enumerate(lines):
        if _KB_SOURCE.search(line):
            return "\n".join(lines[:i] + [supplement] + lines[i:])
    return kb_answer.rstrip() + "\n\n" + supplement


def compose_answer(
    *, question: str, kb: Any, rag: Any,
    kb_evidence: list[dict] | None,
) -> tuple[str, dict]:
    """Single answer, with KB primary and strictly source-backed RAG additions."""
    original = str(getattr(kb, "answer_text", "") or "").strip()
    info: dict[str, Any] = {
        "mode": "kb_primary_rag_verified_additions",
        "status": "kb_only",
        "additions": [],
    }
    if not original or getattr(kb, "error", None):
        info["status"] = "kb_unavailable"
        return original, info
    if not rag or rag.status != "answered" or not rag.sources:
        info["status"] = "rag_no_evidence"
        return original, info
    intent = getattr(getattr(kb, "intent", None), "intent", None)
    if getattr(rag, "format_mode", None) == "rag_exact_source":
        # KB remains primary for structural questions; exact Dataset retrieval
        # is a cross-check, not a second graph assertion or a synonym proof.
        kb_refs = {(str(r.get("graph")), str(r.get("page")), str(r.get("block") or r.get("block_id")))
                   for r in (getattr(kb, "rows", None) or []) if isinstance(r, dict)}
        rag_refs = {(str(s.get("source_graph")), str(s.get("pdf_page")), str(b))
                    for s in rag.sources for b in s.get("source_block_ids", [])}
        info.update({"status":"exact_source_crosscheck",
                     "shared_sourceblocks":len(kb_refs & rag_refs),
                     "rag_only_sourceblocks":len(rag_refs-kb_refs),
                     "kb_only_sourceblocks":len(kb_refs-rag_refs),
                     "semantic_equivalence_asserted":False})
        return original, info
    if intent == "GET_WORD_MEANING_IPA_EXAMPLES":
        # KB SPARQL facts take priority; RAG cannot supply missing word senses,
        # IPA, or sentences from outside the explicitly requested grade.
        info["status"] = "kb_word_facets_rag_crosscheck_only"
        return original, info
    from .lexical_fusion import eligible_lexical_intent, append_checked_lexical
    if eligible_lexical_intent(intent, getattr(rag, "intent", None)):
        return append_checked_lexical(
            original, rag, question=question, kb_evidence=kb_evidence or [],
        )
    if intent not in _UNIT_OVERVIEW:
        info["status"] = "not_unit_overview"
        return original, info
    examples, status = select_rag_examples(
        rag, kb_answer=original, kb_evidence=kb_evidence,
    )
    info["status"] = status
    info["additions"] = examples
    return _insert_examples(original, examples), info


def compose_rag_only(rag: Any) -> str:
    """Readable excerpt-only answer when KB QA is switched off."""
    if not rag or rag.status != "answered" or not rag.sources:
        return getattr(rag, "answer", None) or (
            "RAG chưa có đủ bằng chứng để trả lời. "
            "Hãy chỉ định lớp và Unit cần tìm."
        )
    # This response was constructed from independently validated headword
    # and exact-token sentence source fragments. Never replace a partial
    # result with generic Unit-nearest-neighbour prose; missing facets must
    # remain explicitly missing instead of being filled from RAG similarity.
    if (getattr(rag, 'format_mode', None) == 'rag_source_glossary'
            and (getattr(rag, 'retrieval_trace', {}) or {}).get('route')
            == 'exact_dataset_glossary'):
        # Verified physical source block citations from the registered
        # Dataset already passed run_sources() citation validation. Preserve
        # exact OCR/checked meaning and IPA rather than replacing them with
        # the generic vector-excerpt fallback.
        return rag.answer
    if getattr(rag, 'format_mode', None) in ('rag_exact_source','rag_exact_wordlist'):
        return rag.answer
    if getattr(rag, 'intent', None) == 'GET_WORD_MEANING_IPA_EXAMPLES':
        return rag.answer
    # Typed KB Wordlist data has already passed its image-linked provenance
    # check and is not free-form OCR: do not throw the exact gloss/IPA away.
    if all(s.get("evidence_role") == "glossary_image_checked_not_teacher_approved"
           for s in rag.sources):
        return rag.answer
    examples, status = select_rag_examples(rag, limit=4)
    if not examples:
        # Do not surface full, OCR-merged fragments as a confident answer.
        pages = sorted({
            int(s["pdf_page"]) for s in rag.sources
            if s.get("pdf_page") is not None
        })
        label = ", ".join(str(x) for x in pages[:8])
        return (
            "RAG tìm thấy nội dung trong Dataset KB"
            + (f" (trang PDF {label})" if label else "")
            + ", nhưng chưa có đoạn văn bản đủ rõ để tóm tắt an toàn. "
            "Bạn có thể xem nguyên văn trong phần Truy vấn & nguồn dữ liệu."
        )
    first = rag.sources[0]
    title = _UNIT_NAME.search(str(rag.answer or ""))
    unit_desc = (
        f'Unit {first["unit_number"]}'
        + (f' – {title.group(2).strip()}' if title else '')
        + f' (lớp {first["grade"]}, tập {first["volume"]})'
    )
    pages = ", ".join(str(x) for x in sorted({e["page"] for e in examples}))
    return (
        f"**{unit_desc}**\n"
        f"Trong các đoạn văn bản được tìm thấy, có những câu sau:\n"
        f"{_example_lines(examples)}\n"
        f"*Nguồn: trang PDF {pages}. "
        "Văn bản này chưa thay thế kiểm chứng dữ kiện của KB.*"
    )
