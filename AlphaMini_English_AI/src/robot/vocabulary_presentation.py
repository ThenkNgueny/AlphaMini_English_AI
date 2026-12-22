"""Provenance-bound vocabulary rows for AlphaMini's child-friendly robot UI.

The Core owns both which words are selected and their immutable SourceBlock
evidence. This read-only projection can restore OCR-lost Vietnamese diacritics
only through the *existing* PDF-image/cross-book source ledger; it never
corrects text from a heuristic/dictionary/model at answer time.

Both live Core responses and saved-message previews use the evidence[].raw
records stored by Core, so Chat text, speech and replay are deterministic.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import re

from src.question_answering.wordlist_vi_diacritics_restorations_v1 import restoration_index
from src.question_answering.unit_student_presentation_v5 import meaningful_gloss
from src.question_answering.unit_vocab_display_v1 import valid_ipa

_GRAPH = re.compile(r"^urn:alphamini:kb-v3:source:([0-9a-f]{64})$")
_WORD = re.compile(r"^[A-Za-z][A-Za-z '\-]{0,79}$")
_COUNT = re.compile(r"(?m)^\s*(\d{1,2})\s+từ vựng(?:\s+bắt đầu bằng chữ [A-Z])?\s*:\s*$")
# Core's source-scoped Unit listing has a different, equally valid heading.
# Its evidence may include extra RAG citations after the ordered vocabulary
# records, so the speech projection must select only typed vocabulary proofs.
_SCOPED_COUNT = re.compile(
    r"(?mi)^\s*\*\*Từ vựng Unit\s+(\d{1,2})\s*[—–-]\s*(\d{1,2})\s+"
    r"từ có nguồn\*\*\s*$"
)
_SOURCE_BLOCK = re.compile(r"^d[0-9a-z-]{10,100}$")
# The Core's multi-grade, source-backed listing uses plain numbered rows
# rather than Markdown bold or a Unit Wordlist. Its original answer carries
# page-level provenance, while evidence[].raw identifies the exact PDF block.
_GLOBAL_COUNT = re.compile(
    r"(?mi)^\s*(\d{1,2})\s+từ vựng từ kho Global Success\s*:\s*$"
)
_GLOBAL_ROW = re.compile(
    r"(?mi)^\s*(\d{1,2})\.\s+([A-Za-z][A-Za-z '\-]{0,79}?)\s+"
    r"[—–-]\s+Lớp\s*(\d{1,2}),\s*tập\s*([12]),\s*trang\s*PDF\s*(\d+)\.\s*$"
)


def is_global_vocabulary_answer(result: dict) -> bool:
    return (isinstance(result, dict)
            and result.get("intent") in {"GET_VOCAB", "GET_VOCAB_MEANING", "GET_VOCAB_PRONUNCIATION"}
            and bool(_GLOBAL_COUNT.search(str(result.get("answer_text") or ""))))


def is_scoped_vocabulary_answer(result: dict) -> bool:
    return (isinstance(result, dict)
            and result.get("intent") in {"GET_VOCAB", "GET_VOCAB_MEANING", "GET_VOCAB_PRONUNCIATION"}
            and bool(_SCOPED_COUNT.search(str(result.get("answer_text") or ""))))
_NUMBERED = re.compile(r"(?m)^\s*(\d{1,2})\.\s+\*\*([^*\r\n]+)\*\*")
_SCOPE = re.compile(r"^\s*Lớp\s*(\d{1,2}),?\s*tập\s*([12]),?\s*trang\s*PDF\s*(\d+)", re.I)


@dataclass(frozen=True)
class VocabularyItem:
    number: int
    word: str
    meaning: str | None
    ipa: str | None
    grade: int
    volume: int
    pdf_page: int
    meaning_evidence: str  # pdf_visual_not_gold | source_image_checked | missing
    ipa_evidence: str
    source_graph: str
    block: str


@lru_cache(maxsize=1)
def _source_restorations() -> dict[tuple[str, int, int, int, str, str], tuple[dict, ...]]:
    """Select by physical source, NOT English headword/grade alone."""
    index = {}
    for key, entry in restoration_index().items():
        sha, grade, volume, _unit, page, block, word = key
        identity = (sha, grade, volume, page, block, word)
        index.setdefault(identity, []).append(entry)
    return {key: tuple(items) for key, items in index.items()}


def _source_bound_restored_meaning(raw: dict) -> tuple[str | None, str]:
    graph_match = _GRAPH.fullmatch(str(raw.get("graph") or ""))
    if not graph_match:
        return None, "missing"
    try:
        grade = int(raw["grade"])
        volume = int(raw["volume"])
        page = int(raw["page"])
        block = str(raw["block"])
    except (ValueError, KeyError, TypeError):
        return None, "missing"
    word = " ".join(str(raw.get("word") or "").casefold().split())
    original = str(raw.get("meaning") or "").strip()
    matches = _source_restorations().get(
        (graph_match.group(1), grade, volume, page, block, word), ()
    )
    verified_candidates = [
        entry for entry in matches
        if entry.get("observed_meaning_vi") == original
        and entry.get("restored_meaning_vi")
        and entry.get("evidence", {}).get("approved_by_teacher") is False
        and entry.get("evidence_kind") in (
            "MODEL_VISUAL_ORIGINAL_PDF_TRANSCRIPTION_NOT_HUMAN_GOLD",
            "SAME_HEADWORD_EXACT_DIACRITIC_FOLD_MATCH_OTHER_REGISTERED_PDF_NOT_GOLD",
        )
    ]
    if len(verified_candidates) == 1:
        return str(verified_candidates[0]["restored_meaning_vi"]).strip(), "pdf_visual_not_gold"
    # A separate glossary image review can already provide a checked meaning.
    # Never promote raw PDF OCR to a fact merely because its string looks Vietnamese.
    if raw.get("meaning_status") == "source_image_checked":
        gloss = meaningful_gloss(raw.get("meaning"))
        if gloss:
            return gloss, "source_image_checked"
    return None, "missing"


def _source_bound_selected_meaning(raw: dict) -> tuple[str | None, str]:
    """Use printed/visually checked glosses, never raw OCR or AI drafts."""
    meaning, provenance = _source_bound_restored_meaning(raw)
    if meaning:
        return meaning, provenance
    verified = {
        "source_image_checked": "source_image_checked",
        "model_visual_source_not_gold": "pdf_visual_not_gold",
        "pdf_model_transcribed_not_gold": "pdf_visual_not_gold",
        "crossbook_diacritics_not_gold": "crossbook_reference_not_gold",
        "pdf_printed_gloss_not_gold": "pdf_visual_not_gold",
    }
    status = verified.get(str(raw.get("meaning_status") or ""))
    if status and _GRAPH.fullmatch(str(raw.get("graph") or "")) and _SOURCE_BLOCK.fullmatch(str(raw.get("block") or "")):
        gloss = meaningful_gloss(raw.get("meaning"))
        if gloss:
            return gloss, status
    return None, "missing"


def _source_bound_ipa(raw: dict) -> tuple[str | None, str]:
    """Prioritize picture-checked source IPA; next use an independent dictionary.

    In particular, never present a raw OCR value like '/pICAe/' as textbook
    IPA. The external reference has independent non-Gold provenance.
    """
    if raw.get("pronunciation_status") == "source_image_checked":
        ipa = valid_ipa(raw.get("pronunciation"))
        if ipa:
            return ipa, "source_image_checked"
    from src.question_answering.unit_pronunciation_dictionary_v1 import cmudict_ipa
    result = cmudict_ipa(str(raw.get("word") or ""))
    ipa = valid_ipa(result.get("ipa"))
    if result.get("ipa_provenance") == "cmudict_0_7b_en_us" and ipa:
        return ipa, "dictionary_reference_not_gold"
    return None, "missing"


def _raw_evidence(result: dict) -> list[dict]:
    evidence = result.get("evidence")
    if isinstance(evidence, list) and evidence:
        values = [e.get("raw") for e in evidence if isinstance(e, dict)]
        if values and all(isinstance(row, dict) for row in values):
            return values
    values = result.get("rows")
    if isinstance(values, list):
        return [x for x in values if isinstance(x, dict)]
    return []


def vocabulary_items(result: dict) -> list[VocabularyItem]:
    """Only project an exact numbered list with same-position Core evidence."""
    if not isinstance(result, dict) or result.get("error") or not result.get("evidence"):
        return []
    if result.get("intent") not in {
        "GET_VOCAB", "GET_VOCAB_MEANING", "GET_VOCAB_PRONUNCIATION",
    }:
        return []
    text = str(result.get("answer_text") or "")
    heading = _COUNT.search(text)
    scoped = _SCOPED_COUNT.search(text)
    global_list = _GLOBAL_COUNT.search(text)
    global_provenance = _GLOBAL_ROW.findall(text) if global_list else []
    numbered = ([(num, word) for num, word, _, _, _ in global_provenance]
                if global_list else _NUMBERED.findall(text))
    if global_list:
        # A Global Success inventory can combine pages and grades. Every
        # listed term needs its own aligned primary SourceBlock proof; a Core
        # answer with merely a headline or a citation is NOT sufficient.
        evidence = result.get("evidence")
        count = int(global_list.group(1))
        if (not isinstance(evidence, list) or not 1 <= count <= 50
                or len(evidence) != count or len(global_provenance) != count
                or any(not isinstance(p, dict) or p.get("predicate") != "vocabulary"
                       for p in evidence)):
            return []
        rows = [proof.get("raw") for proof in evidence]
    elif scoped:
        # A scoped Unit answer carries one 'vocabulary' proof per selected
        # word PLUS extra RAG citations. Only the primary typed rows count.
        evidence = result.get("evidence")
        if not isinstance(evidence, list):
            return []
        rows = [proof.get("raw") for proof in evidence
                if isinstance(proof, dict) and proof.get("predicate") == "vocabulary"]
        count = int(scoped.group(2))
        if not rows or not 1 <= count <= 50 or count != len(rows) or len(numbered) != count:
            return []
    else:
        rows = _raw_evidence(result)
        if not heading or not numbered or len(numbered) != len(rows) or int(heading.group(1)) != len(rows):
            return []
    if not all(isinstance(row, dict) for row in rows):
        return []
    if scoped and len({(str(row.get("graph")), str(row.get("grade")),
                        str(row.get("volume"))) for row in rows}) != 1:
        return []
    items: list[VocabularyItem] = []
    for position, ((number, literal_word), row) in enumerate(zip(numbered, rows), 1):
        word = str(row.get("label") if global_list else row.get("word") or "").strip()
        if not (_WORD.fullmatch(word) and int(number) == position
                and literal_word.strip().casefold() == word.casefold()):
            return []
        if global_list:
            # Core must identify an actual vocabulary SourceBlock, not an
            # arbitrary grammar line containing an English-looking token.
            proof = result["evidence"][position - 1]
            _, _, literal_grade, literal_volume, literal_page = global_provenance[position - 1]
            if (row.get("kind") != "vocabulary"
                    or str(row.get("display_label") or "").strip() != word
                    or str(proof.get("object") or "").strip() != word
                    or str(row.get("block") or "") == ""
                    or not _SOURCE_BLOCK.fullmatch(str(row.get("block") or ""))
                    or any(str(row.get(key) or "") != expected for key, expected in (
                        ("grade", literal_grade), ("volume", literal_volume),
                        ("page", literal_page)))):
                return []
        elif scoped:
            # This variant is produced by the independently source-verified
            # Unit learning reader, not by the simple glossary renderer.
            # Reject ordinary OCR lines, grammar blocks and orphan citations.
            anchors = row.get("source_blocks")
            if (row.get("source_type") != "exact_unit_learning_block"
                    or row.get("kind") != "vocabulary"
                    or not isinstance(anchors, list) or not anchors
                    or not all(isinstance(b, str) and _SOURCE_BLOCK.fullmatch(b)
                               for b in anchors)
                    or str(row.get("block")) not in anchors):
                return []
        elif not global_list and row.get("source_type") != "verified_glossary_row":
            return []
        graph = str(row.get("graph") or "")
        if not _GRAPH.fullmatch(graph) or not row.get("block"):
            return []
        try:
            grade, volume, page = (int(row[k]) for k in ("grade", "volume", "page"))
        except (KeyError, ValueError, TypeError):
            return []
        # The Core's selected source spelling drives every enrichment. For
        # Global Success lists, raw evidence calls this field 'label', not 'word'.
        # Do not mutate Core evidence or infer a different headword.
        source_row = {**row, "word": word}
        meaning, provenance = _source_bound_selected_meaning(source_row)
        ipa, ipa_provenance = _source_bound_ipa(source_row)
        # Some English-only books do not PRINT Vietnamese glosses or IPA.
        # A separate explicitly non-textbook learning reference can fill those
        # fields only for this exact word + grade + volume; never claim that
        # the Vietnamese translation came from the source PDF.
        if meaning is None or ipa is None:
            from .vocabulary_learning_reference_v1 import reference_for
            reference = reference_for(word, grade, volume)
            if meaning is None and reference.get("meaning_vi"):
                meaning, provenance = (reference["meaning_vi"],
                                       "editorial_reference_not_gold")
            if ipa is None:
                checked_ipa = valid_ipa(reference.get("ipa_en_us"))
                if checked_ipa:
                    ipa, ipa_provenance = checked_ipa, "editorial_reference_not_gold"
        items.append(VocabularyItem(
            number=position, word=word, meaning=meaning, ipa=ipa,
            grade=grade, volume=volume, pdf_page=page,
            meaning_evidence=provenance, ipa_evidence=ipa_provenance,
            source_graph=graph, block=str(row["block"]),
        ))
    return items


def format_vocabulary_display(result: dict, items: list[VocabularyItem]) -> str:
    """Compact student list: English headword / IPA / meaning, one row per word."""
    if not items:
        return ""
    original = str(result.get("answer_text") or "")
    match = (_COUNT.search(original) or _SCOPED_COUNT.search(original)
             or _GLOBAL_COUNT.search(original))
    header = match.group(0).strip().strip("*") if match else f"{len(items)} từ vựng:"
    # An unscoped random sample is an educational list, not a data-quality audit.
    # Only show complete source/reference-backed entries as usable vocabulary.
    # Never silently pretend that five complete entries satisfy a request for ten.
    sample_list = bool(_COUNT.search(original))
    shown = ([item for item in items if item.meaning and item.ipa]
             if sample_list else items)
    if sample_list and len(shown) != len(items):
        header = f"{len(shown)}/{len(items)} từ vựng có đủ nghĩa và IPA:"
    lines = [header, ""]
    if sample_list and not shown:
        lines.append("Chưa có từ nào trong mẫu này đủ nghĩa tiếng Việt và IPA đã đối chiếu; không thể trả danh sách hoàn chỉnh.")
    for index, item in enumerate(shown, 1):
        visible_word = "I" if item.word.casefold() == "i" else item.word
        number = index if sample_list else item.number
        line = f"{number}. **{visible_word}**"
        if item.ipa:
            line += f"  {item.ipa}"
        if item.meaning:
            line += f"  — {item.meaning}"
        lines.append(line)
    lines.append("")
    # Evidence labels are condensed into a single teacher-facing disclosure.
    if any(item.meaning_evidence == "editorial_reference_not_gold"
           or item.ipa_evidence == "editorial_reference_not_gold"
           for item in items):
        lines.append("Ghi chú: Một số nghĩa/IPA là tham khảo bổ sung, chưa được giáo viên duyệt.")
    elif any(item.meaning_evidence == "pdf_visual_not_gold"
             or item.ipa_evidence == "dictionary_reference_not_gold"
             for item in items):
        lines.append("Ghi chú: Một số thông tin đối chiếu nguồn hoặc từ điển, chưa duyệt độc lập.")
    missing_meaning = sum(not item.meaning for item in items)
    missing_ipa = sum(not item.ipa for item in items)
    if sample_list and len(shown) != len(items):
        lines.append(
            f"Không thể đáp ứng đủ {len(items)} từ có nghĩa và IPA: "
            f"chỉ {len(shown)} từ đáp ứng; {len(items) - len(shown)} từ chưa đủ dữ liệu. "
            "Các từ chưa đủ không được hiển thị như mục đã hoàn thiện."
        )
    if missing_meaning or missing_ipa:
        outstanding = []
        if missing_meaning:
            outstanding.append(f"{missing_meaning} mục thiếu nghĩa")
        if missing_ipa:
            outstanding.append(f"{missing_ipa} mục thiếu IPA")
        lines.append("Chưa hoàn thiện: " + "; ".join(outstanding) + ".")
    groups: dict[tuple[int, int], set[int]] = {}
    for item in items:
        groups.setdefault((item.grade, item.volume), set()).add(item.pdf_page)
    lines.append("Nguồn:")
    for (grade, volume), pages in sorted(groups.items()):
        lines.append(
            f"- Global Success, lớp {grade}, tập {volume}, trang PDF {', '.join(map(str, sorted(pages)))}."
        )
    return "\n".join(lines).rstrip()


def spoken_vocabulary(result: dict, items: list[VocabularyItem], *, limit=3000) -> str:
    """Read English headwords only; never Vietnamese meanings or IPA symbols.

    The visual answer is richer; robot sound stays faithful to the wordlist.
    Do not omit entries silently, even when a list is long.
    """
    if not items:
        return ""
    # Speech follows the exact same complete-only sample subset as the screen.
    if _COUNT.search(str(result.get("answer_text") or "")):
        items = [item for item in items if item.meaning and item.ipa]
        if not items:
            return ""
    spoken = ". ".join("I" if item.word.casefold() == "i" else item.word for item in items) + "."
    return spoken if len(spoken) <= limit else ""
