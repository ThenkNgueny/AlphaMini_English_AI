"""Read-only inverse lexical mappings from scanned Global Success Wordlists.

Forward mapping is English headword -> IPA/meaning.  This module provides
source-verified reverse IPA/meaning -> candidate headwords and explicit
headword/IPA verification. A shared IPA or translation is NOT owl:sameAs,
and unreviewed OCR is never promoted to an approved Word Sense.
"""
from __future__ import annotations
from src.data_source import source_dataset_path, dataset_path as resolve_dataset_path, datasets_root

import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from .entity_linker import EntityLinkingResult
from .intent_classifier import IntentDecision
from .lexical_intent_v3 import LexicalQuestion
from .service import QAResult, QAService
from .source_glossary_v3 import (
    SOURCE_GRAPH_PREFIX,
    GlossaryRow,
    _load_physical_dataset_cached,
    _validated_rows,
    _visually_checked_overrides,
    glossary_rows_for_term,
    normalize_headword,
)

_SHA_GRAPH = re.compile(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}\Z")
_MAX_MATCHED_ROWS = 72


def normalize_ipa(value: str) -> str:
    """Normalize typographic length/spacing only; NEVER equate phonemes."""
    normalized = unicodedata.normalize("NFKC", value or "").strip().casefold()
    if normalized.startswith("/") and normalized.endswith("/"):
        normalized = normalized[1:-1]
    normalized = re.sub(r"\s+", "", normalized)
    return normalized.replace(":", "ː")


def _ipa_variant_candidate(source_ipa: str, requested_ipa: str) -> bool:
    """Suggest narrow notation or regional IPA variants; never invent a match.

    Stress ASCII/IPA marks and syllable separators are not phonemes.
    Word-final /ər/ versus /ə/ can be a regional pronunciation variant,
    but is NOT a certified exact match. Never conflate /i/ with /ɪ/.
    """
    observed = normalize_ipa(source_ipa)
    expected = normalize_ipa(requested_ipa)
    if not observed or not expected or observed == expected:
        return False

    def notation(value: str) -> str:
        return value.replace("ˈ", "'").replace("ˌ", ",").replace(".", "")

    left, right = notation(observed), notation(expected)
    if left == right:
        return True
    if len(left) < 4 or len(right) < 4:
        return False
    if (
        (left.endswith("ər") and right == left[:-1]) or
        (right.endswith("ər") and left == right[:-1])
    ):
        return True

    # One omitted unstressed schwa between consonants can be an OCR
    # omission. This is ONLY a source-backed candidate, not exact IPA.
    consonants = set("pbtdkɡgfvszʃʒhθðmnŋlrwjʧʤ")
    def one_missing_schwa(shorter: str, longer: str) -> bool:
        if len(longer) != len(shorter) + 1:
            return False
        for idx in range(2, len(longer)-1):
            if (longer[idx] == "ə" and
                longer[idx-1] in consonants and
                longer[idx+1] in consonants and
                longer[:idx] + longer[idx+1:] == shorter):
                return True
        return False
    return one_missing_schwa(left, right) or one_missing_schwa(right, left)


def normalize_vi_meaning(value: str, *, strip_accents: bool = False) -> str:
    text = unicodedata.normalize("NFC", value or "").casefold()
    if strip_accents:
        text = "".join(
            c for c in unicodedata.normalize("NFD", text)
            if unicodedata.category(c) != "Mn"
        ).replace("đ", "d")
    return re.sub(r"\s+", " ", text.strip(" \t\r\n.,;:?!\"'")).strip()


@lru_cache(maxsize=16)
def _scan_book_rows(
    dataset_path: str, source_sha256: str, mtime_ns: int, size: int,
    grade: int, volume: int,
) -> tuple[GlossaryRow, ...]:
    """Invert the SAME source-row join as headword lookup; auto-invalidate on ingest."""
    dataset = _load_physical_dataset_cached(
        dataset_path, source_sha256, mtime_ns, size,
    )
    if dataset.get("source_sha256") != source_sha256:
        raise RuntimeError("Physical Dataset source SHA differs from QA graph")
    return tuple(glossary_rows_for_term(dataset, None, grade=grade, volume=volume))


def _scoped_rows(service: QAService, entities: EntityLinkingResult) -> tuple[
    list[GlossaryRow], list[str],
]:
    index = service._graph_index()
    selected = [
        graph for graph in index.dataset_graphs
        if _SHA_GRAPH.fullmatch(graph) and index.dataset_books.get(graph)
        and (not entities.grades or
             index.dataset_books[graph][0].grade in entities.grades)
        and (not entities.volumes or
             index.dataset_books[graph][0].volume in entities.volumes)
    ]
    found: list[GlossaryRow] = []
    for graph in selected:
        sha = graph.removeprefix(SOURCE_GRAPH_PREFIX)
        path = source_dataset_path(sha)
        # A stale Fuseki index, isolated test graph, or concurrently removed
        # Dataset is not a readable glossary. Fail closed for this source;
        # never crash QA or silently substitute another book's headwords.
        try:
            stat = path.stat()
        except (FileNotFoundError, NotADirectoryError, PermissionError):
            continue
        book = index.dataset_books[graph][0]
        found.extend(_scan_book_rows(
            str(path.resolve()), sha, stat.st_mtime_ns, stat.st_size,
            book.grade, book.volume,
        ))
    if entities.pages:
        found = [r for r in found if r.page in entities.pages]
    if entities.units:
        # Wordlist has optional U<integer> cells. Never silently return
        # unrelated rows when requested Unit metadata is unavailable.
        unit_pattern = re.compile(r"^[\sＵ∪Uu]*[UuＵ∪]\s*(\d{1,2})$")
        found = [r for r in found if r.unit_text and
                 (m := unit_pattern.fullmatch(r.unit_text)) and
                 int(m.group(1)) in entities.units]
    found.sort(key=lambda r: (
        r.grade, r.volume, r.page, normalize_headword(r.word),
        r.parts[0][1] if r.parts else "",
    ))
    return found, sorted(selected)


def _match_score(row: GlossaryRow, query: LexicalQuestion) -> int:
    """2 exact source/review; 1 unapproved IPA-variant or OCR-nearby gloss."""
    meaning_fix, ipa_fix, _ = _visually_checked_overrides(row)
    if query.intent in ("FIND_WORD_BY_IPA", "VERIFY_WORD_IPA"):
        observed = ipa_fix or row.ipa_ocr or ""
        expected = query.value if query.intent == "VERIFY_WORD_IPA" else query.term
        if observed and expected and normalize_ipa(observed) == normalize_ipa(expected):
            return 2
        return 1 if _ipa_variant_candidate(observed, expected or "") else 0
    if query.intent == "FIND_WORD_BY_MEANING":
        observed = meaning_fix or row.meaning_ocr or ""
        expected = query.term
        if observed and normalize_vi_meaning(observed) == normalize_vi_meaning(expected):
            return 2
        if (observed and
                normalize_vi_meaning(observed, strip_accents=True) ==
                normalize_vi_meaning(expected, strip_accents=True)):
            return 1
    return 0


def answer_reverse_glossary(
    service: QAService, question: str, *,
    lexical: LexicalQuestion, intent: IntentDecision,
    entities: EntityLinkingResult,
) -> QAResult:
    """Answer using only SHA-addressed, SourceBlock-read-back lexical rows."""
    if lexical.intent not in (
        "FIND_WORD_BY_IPA", "FIND_WORD_BY_MEANING", "VERIFY_WORD_IPA",
    ):
        raise ValueError("Reverse glossary cannot serve this lexical intent")
    # Unlike anaphoric questions, reverse queries explicitly supply their
    # IPA/gloss and never inherit an unrelated previous word's grade/volume.
    if entities.lessons:
        # Wordlist row metadata does not identify Lesson boundaries. Even
        # Unit+Lesson must not silently widen to a whole Unit or book.
        return QAResult(
            question=question, intent=intent, entities=entities,
            planned=None, sparql_query=None, rows=[], graphs=[],
            answer_text="Wordlist chưa có ranh giới Lesson đủ tin cậy cho truy vấn ngược. Hãy lọc theo lớp/tập/Unit hoặc trang PDF; không tự mở rộng sang bài khác.",
            error="ambiguous_lesson_scope", context=service.context,
        )
    def choose_source_pairs(
        rows: list[GlossaryRow],
    ) -> tuple[list[tuple[GlossaryRow, int]], str]:
        # Pure selection: NEVER invent IPA, labels or semantic equivalence.
        scores = [(row, _match_score(row, lexical)) for row in rows]
        if lexical.intent == "VERIFY_WORD_IPA":
            selected = [
                (row, score) for row, score in scores
                if normalize_headword(row.word) == normalize_headword(lexical.term)
            ]
            label = ("matched" if any(score == 2 for _, score in selected)
                     else "ipa_variant_candidate" if any(score == 1 for _, score in selected)
                     else "not_confirmed")
        else:
            strong = [(row, score) for row, score in scores if score == 2]
            selected = strong or [(row, score) for row, score in scores if score == 1]
            label = ("matched" if strong else
                     "ipa_variant_candidate" if lexical.intent == "FIND_WORD_BY_IPA"
                     else "ocr_approximation")
        return selected, label

    candidates, graphs = _scoped_rows(service, entities)
    chosen_pairs, status = choose_source_pairs(candidates)

    # Sources can be indexed after a session starts. On an apparent miss,
    # re-read the actual Fuseki source graph index and disk-backed OCR once.
    # Otherwise a stale in-process catalogue may yield "not found" even when
    # a full SHA-addressed source row exists. This never scans/answers from
    # an unverified graph; every eventual match still requires RDF readback.
    invalidate = getattr(service, "invalidate_index", None)
    if not chosen_pairs and callable(invalidate):
        invalidate()
        _scan_book_rows.cache_clear()
        refreshed_candidates, refreshed_graphs = _scoped_rows(service, entities)
        # An empty transient catalogue read must not erase a graph scope
        # that was present before refreshing. This only affects the
        # "no evidence" message, never bypasses source-block readback.
        if refreshed_graphs:
            candidates, graphs = refreshed_candidates, refreshed_graphs
            chosen_pairs, status = choose_source_pairs(candidates)

    if not graphs:
        return QAResult(
            question=question, intent=intent, entities=entities,
            planned=None, sparql_query=None, rows=[], graphs=[],
            answer_text="Không có Wordlist thuộc lớp/tập đang yêu cầu trong kho.",
            error="source_scope_not_found", context=service.context,
        )

    if not chosen_pairs:
        direction = "phiên âm" if lexical.intent != "FIND_WORD_BY_MEANING" else "nghĩa tiếng Việt"
        return QAResult(
            question=question, intent=intent, entities=entities,
            planned=None, sparql_query=None, rows=[], graphs=graphs,
            answer_text=(
                f"Chưa tìm thấy mục từ có {direction} “{lexical.term}” "
                "trong các hàng Wordlist có đủ cột nguồn. "
                "Đây không phải bằng chứng từ đó không tồn tại: OCR hoặc "
                "Mapping còn thiếu có thể ảnh hưởng kết quả."
            ),
            error="reverse_glossary_no_evidence", context=service.context,
        )

    truncated = len(chosen_pairs) > _MAX_MATCHED_ROWS
    chosen_pairs = chosen_pairs[:_MAX_MATCHED_ROWS]
    verified, sparql, payload = _validated_rows(
        service, [row for row, _ in chosen_pairs],
    )
    if len(verified) != len(chosen_pairs):
        raise RuntimeError(
            f"Reverse glossary SourceBlock mismatch: {len(verified)}/{len(chosen_pairs)}"
        )

    rows: list[dict[str, str]] = []
    for candidate, match_score in chosen_pairs:
        for kind, block, raw_text in candidate.parts:
            rows.append({
                "kind": "reverse_" + kind,
                "label": raw_text,
                "block": block,
                "headword": normalize_headword(candidate.word),
                "grade": str(candidate.grade),
                "volume": str(candidate.volume),
                "page": str(candidate.page),
                "pdf": candidate.pdf,
                "graph": candidate.graph_uri,
                "match_quality": (
                    "exact_or_checked" if match_score == 2 else
                    "ipa_variant_unverified" if lexical.intent in (
                        "FIND_WORD_BY_IPA", "VERIFY_WORD_IPA"
                    ) else "ocr_nearby"
                ),
            })

    if lexical.intent == "VERIFY_WORD_IPA":
        if status == "matched":
            lines = [
                f"Trong Wordlist đã scan, từ “{lexical.term}” "
                f"có phiên âm “{lexical.value}” tại các nguồn sau:"
            ]
            display_pairs = [(r, score) for r, score in chosen_pairs if score == 2]
        elif status == "ipa_variant_candidate":
            lines = [
                f"Chưa xác nhận chính xác phiên âm “{lexical.value}” cho "
                f"từ “{lexical.term}”; có biến thể IPA gần khớp trong nguồn:",
            ]
            display_pairs = [(r, score) for r, score in chosen_pairs if score == 1]
        else:
            lines = [
                f"Không xác nhận được phiên âm “{lexical.value}” cho "
                f"từ “{lexical.term}” từ các hàng Wordlist đã kiểm chứng.",
                "Các hàng nguồn thực tế ghi:",
            ]
            display_pairs = chosen_pairs
    elif lexical.intent == "FIND_WORD_BY_IPA":
        prefix = ("Ứng viên gần khớp phiên âm" if status == "ipa_variant_candidate"
                  else "Tra phiên âm")
        lines = [f"{prefix} “{lexical.term}” → từ tiếng Anh (theo Wordlist):"]
        display_pairs = chosen_pairs
    else:
        lines = [f"Tra nghĩa tiếng Việt “{lexical.term}” → từ tiếng Anh (theo Wordlist):"]
        display_pairs = chosen_pairs

    unique_terms = set()
    for row, match_score in display_pairs:
        meaning_fix, ipa_fix, image_checked = _visually_checked_overrides(row)
        unique_terms.add(normalize_headword(row.word))
        ipa_shown = ipa_fix or row.ipa_ocr or "chưa nhận dạng"
        meaning_shown = meaning_fix or row.meaning_ocr or "chưa nhận dạng"
        label = "PDF đã đối chiếu" if image_checked else "OCR chưa đối chiếu PDF"
        lines.append(
            f"- {row.word} — {ipa_shown}; nghĩa: {meaning_shown} "
            f"— lớp {row.grade}, tập {row.volume}, trang PDF {row.page} "
            f"({label})."
        )
    if status == "ipa_variant_candidate":
        lines.append(
            "⚠ Chỉ là ứng viên theo ký hiệu IPA, biến thể /r/ cuối hoặc "
            "OCR có thể làm thiếu âm /ə/; **không phải kết quả khớp chính xác**. "
            "Phiên âm trong dòng trên là chuỗi nguồn PDF/OCR. Cần đối chiếu "
            "cách phát âm, không tự công nhận hai chuỗi là một Word Sense."
        )
    if lexical.intent == "FIND_WORD_BY_MEANING" and status == "ocr_approximation":
        lines.append(
            "⚠ Chỉ khớp gần đúng khi bỏ dấu tiếng Việt từ OCR; "
            "đây là ứng viên cần đối chiếu PDF, chưa phải nghĩa được xác nhận."
        )
    if len(unique_terms) > 1:
        lines.append(
            "Nhiều mục từ khớp: đây là các ứng viên riêng biệt, "
            "không được tự động nhập làm một Word Sense."
        )
    if truncated:
        lines.append(
            "⚠ Đã đạt giới hạn 72 hàng nguồn; cần lọc lớp/tập để xem đầy đủ."
        )
    lines.append(
        "Tất cả cặp từ–phiên âm–nghĩa có ID SourceBlock trong phần "
        "“Truy vấn & nguồn dữ liệu”; dữ liệu OCR chưa được mặc nhiên phê duyệt."
    )
    return QAResult(
        question=question, intent=intent, entities=entities,
        planned=None, sparql_query=sparql, rows=rows,
        answer_text="\n".join(lines),
        error=("reverse_ipa_variant_needs_review"
               if status == "ipa_variant_candidate" else
               "ipa_mapping_not_confirmed"
               if lexical.intent == "VERIFY_WORD_IPA" and status != "matched" else
               "reverse_meaning_ocr_needs_review" if status == "ocr_approximation"
               else None),
        raw_bindings=payload.get("results", {}).get("bindings", []),
        graphs=sorted({row.graph_uri for row, _ in chosen_pairs}),
        context=service.context,
    )
