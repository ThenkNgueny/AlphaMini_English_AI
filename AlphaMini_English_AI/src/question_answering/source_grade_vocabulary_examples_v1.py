"""Paged curriculum Wordlist + one verifiable textbook sentence per word.

Corrects a compound all-vocabulary query accidentally classified as "one
sentence". Sources: immutable per-PDF Dataset Wordlist cells + independent
same-grade source sentences, both checked via read-only Fuseki SourceBlock
readback. No hardcoded word lists, generated sentences or whole-book page
substitution. Missing examples remain explicitly missing.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .entity_linker import link_entities
from .intent_classifier import IntentDecision
from .semantic_facets_v3 import fold
from .service import QAResult
from .multigrade_vocab_bundle_v1 import (
    _books_by_grade, _normal, _eligible_headword,
    _ranked_examples, _word_answer, _exact_source_validation,
)

_ALL = re.compile(
    r"\b(?:tat\s+ca|toan\s+bo|day\s+du|het|full|all|entire|every)\b"
)
_WORDS = re.compile(r"\b(?:tu\s+vung|tu\s+moi|vocabulary|vocab|words?)\b")
_EACH = re.compile(r"\b(?:moi\s+tu|tung\s+tu|each\s+word|per\s+word)\b")
_EXAMPLE = re.compile(
    r"\b(?:cau|vi\s+du|sentences?|examples?)\b"
)
_ACTION = re.compile(
    r"\b(?:cho|lay|liet\s+ke|tim|tong\s+hop|show|list|give|find|get)\b"
)
_GRADE = re.compile(r"\b(?:lop|khoi|grade|class)\s*(1[0-2]|[1-9])\b")
_VOLUME = re.compile(r"\b(?:tap|quyen|volume|vol|book)\s*([12])\b")
_ONE_PER = re.compile(
    r"\b(?:(?:moi\s+tu|tung\s+tu|each\s+word|per\s+word)\b.{0,55}"
    r"(?:1|mot|one)\s*(?:cau|vi\s+du|sentence|example)|"
    r"(?:1|mot|one)\s*(?:cau|vi\s+du|sentence|example)"
    r".{0,55}\b(?:moi\s+tu|tung\s+tu|each\s+word|"
    r"per\s+word|for\s+each\s+word))\b"
)
_CONTINUE = re.compile(
    r"^(?:tiep|tiep\s+theo|xem\s+tiep|cho\s+tiep|"
    r"cho\s+tui\s+xem\s+tiep|next|next\s+page|continue|"
    r"xem\s+phan\s+tiep|phan\s+tiep|"
    r"tiep\s+\d{1,2}\s+tu)\s*[.!?]*$"
)
_PAGE_SIZE = 15


@dataclass(frozen=True)
class GradeVocabularyAllExamplesRequest:
    grade: int
    volume: int | None = None


def parse_grade_vocabulary_all_examples(
    question: str,
) -> GradeVocabularyAllExamplesRequest | None:
    """Recognize four independent constraints: all + grade + words + 1/word."""
    text = fold(question or "")
    if not 20 <= len(text) <= 700:
        return None
    if not all(p.search(text) for p in (
        _ALL, _WORDS, _EACH, _EXAMPLE,
    )):
        return None
    if not _ONE_PER.search(text):
        return None
    # A named Unit or page-specific request is NOT an entire grade Wordlist.
    if re.search(r"\b(?:unit|trang|page)\s*\d{1,3}\b", text):
        return None
    grade_matches = _GRADE.findall(text)
    if len(grade_matches) != 1:
        return None
    volumes = _VOLUME.findall(text)
    if len(volumes) > 1:
        return None
    return GradeVocabularyAllExamplesRequest(
        int(grade_matches[0]), int(volumes[0]) if volumes else None,
    )


def _catalogue(service, request: GradeVocabularyAllExamplesRequest):
    source_books = _books_by_grade(service, (request.grade,)).get(request.grade, [])
    if request.volume is not None:
        source_books = [b for b in source_books if b[2] == request.volume]
    # Authoritative identity depends on SHA of each original source PDF;
    # a resuming Chat must not silently switch corpora after ingest updates.
    source_shas = sorted(b[3] for b in source_books)
    terms = {}
    for graph, grade, volume, sha, glossary, _ in source_books:
        for row in glossary:
            if not _eligible_headword(row):
                continue
            name = _normal(row.word)
            # De-duplicate same term across the grade's two Wordlists.
            terms.setdefault(name, row)
    ordered = []
    for word, head in sorted(terms.items()):
        candidates = _ranked_examples(word, source_books, 1)
        # A source sentence may occur in either volume of THE SAME grade.
        # Prefer the Wordlist's own volume when both provide usable examples.
        best = next((r for r in candidates
                     if int(r["volume"]) == head.volume), None)
        ordered.append((word, head, best or (candidates[0] if candidates else None)))
    return ordered, source_shas


def _answer(service, question: str, request: GradeVocabularyAllExamplesRequest,
            *, offset: int) -> QAResult:
    intent = IntentDecision(
        "LIST_GRADE_VOCAB_WITH_SENTENCES", .99,
        "complete_grade_wordlist_one_source_sentence_each",
        action="list", content_type="vocabulary",
    )
    entities = link_entities(question)
    context = getattr(service, "context", None)

    def pack(message, rows=None, *, error=None, graphs=None, query=None):
        return QAResult(
            question=question, intent=intent, entities=entities,
            planned=None, sparql_query=query, rows=rows or [],
            graphs=graphs or [], answer_text=message,
            error=error, context=context,
        )

    all_words, source_shas = _catalogue(service, request)
    if not source_shas:
        if context:
            context.grade_vocab_listing = None
        return pack(
            "Chưa có Dataset Wordlist được xác minh cho lớp/tập này.",
            error="grade_wordlist_source_not_found",
        )

    if context and context.grade_vocab_listing:
        state = context.grade_vocab_listing
        if state.get("sha") != source_shas:
            context.grade_vocab_listing = None
            return pack(
                "Dữ liệu sách đã thay đổi từ lần xem trước. "
                "Hãy yêu cầu liệt kê lại để tránh nhầm nguồn.",
                error="grade_vocab_source_changed",
            )

    if offset < 0 or offset >= len(all_words):
        if context:
            context.grade_vocab_listing = None
        return pack(
            "Đã hết danh sách từ vựng trong phạm vi sách được chọn. "
            f"Tổng số mục từ đủ điều kiện: {len(all_words)}."
        )

    shown = all_words[offset:offset + _PAGE_SIZE]
    source_rows = []
    for _, head, example in shown:
        word_row = _word_answer(head)
        word_row["_source_pairs"] = tuple(
            (block, head.page, raw)
            for _, block, raw in head.parts
        )
        source_rows.append(word_row)
        if example:
            source_rows.append(dict(example))

    # The source list may be built from immutable Dataset JSON, but only
    # the exact matching RDF SourceBlocks are exposed as verified answers.
    verification = _exact_source_validation(service, source_rows)
    matched = verification["matched"]
    valid_words = []
    valid_examples = {}
    for word, head, example in shown:
        evidence = _word_answer(head)
        all_cells = tuple(
            (head.graph_uri, block, int(head.page), raw)
            for _, block, raw in head.parts
        )
        if not all(key in matched for key in all_cells):
            continue
        valid_words.append(evidence)
        if example:
            key = (
                example["graph"], example["block"],
                int(example["page"]), example["label"],
            )
            if key in matched:
                valid_examples[word] = example

    covered = sum(example is not None for _, _, example in all_words)
    total = len(all_words)
    end = min(total, offset + _PAGE_SIZE)
    lines = [
        f"**Từ vựng Global Success lớp {request.grade}"
        + (f", tập {request.volume}" if request.volume else ", cả hai tập")
        + f" — mục {offset + 1}–{end}/{total}.**",
        f"Đã nhận diện {total} mục từ Wordlist đủ điều kiện; "
        f"{covered} mục có ít nhất một câu nguồn phù hợp; "
        f"{total - covered} mục chưa có câu nguyên văn đạt tiêu chí.",
        "Danh sách dưới đây không phải toàn bộ từ xuất hiện trong sách; "
        "chỉ lấy mục từ có đủ hàng Wordlist được nhận dạng.",
    ]

    visible = []
    found_sentences = 0
    for position, (word, head, example) in enumerate(shown, offset + 1):
        entry = next((row for row in valid_words
                      if row["word"] == word), None)
        if not entry:
            lines.append(
                f"{position}. **{word}** — Không xác minh được toàn bộ "
                "ô Wordlist qua SourceBlock; không công bố như dữ liệu đã duyệt."
            )
            continue
        lines.append(
            f"{position}. **{word}** — Wordlist lớp {entry['grade']}, "
            f"tập {entry['volume']}, trang PDF {entry['page']}."
        )
        visible.append({
            **{k: v for k, v in entry.items() if not k.startswith("_")},
            "source_validation": "rdf_sourceblock_exact_readback",
            "has_verified_source_sentence": word in valid_examples,
        })
        example = valid_examples.get(word)
        if example:
            found_sentences += 1
            lines.append(
                f"   Câu: **{example['display_label']}** "
                f"(lớp {example['grade']}, tập {example['volume']}, "
                f"trang PDF {example['page']})."
            )
            visible.append({
                **{k: v for k, v in example.items()
                   if not k.startswith("_")},
                "source_validation": "rdf_sourceblock_exact_readback",
            })
        else:
            lines.append(
                "   Câu: Chưa tìm thấy câu hoàn chỉnh chứa đúng từ này "
                "và có nguồn PDF đạt tiêu chí; không tự sáng tác."
            )

    if context:
        next_offset = end
        context.grade_vocab_listing = (
            {"v": 1, "grade": request.grade, "volume": request.volume,
             "next_offset": next_offset, "sha": source_shas}
            if next_offset < total else None
        )
    lines.append(
        f"**Trang này:** {len(valid_words)}/{len(shown)} từ có hàng Wordlist "
        f"được đối chiếu RDF; {found_sentences}/{len(shown)} có câu nguồn."
    )
    if end < total:
        lines.append(
            f"Còn {total - end} mục. Trả lời **“tiếp”** để xem "
            f"các mục {end + 1}–{min(total, end + _PAGE_SIZE)} "
            "trong cùng phiên Chat."
        )
    else:
        lines.append("**Đã xem hết** danh sách mục từ đủ điều kiện.")
    lines.append(
        "Mỗi câu tiếng Anh là trích đoạn có SourceBlock riêng, "
        "không phải câu do AI tự tạo. Các Wordlist chưa được duyệt "
        "toàn bộ về nghĩa/IPA; câu còn thiếu không được điền bằng suy đoán."
    )

    return pack(
        "\n".join(lines), visible,
        graphs=sorted({r["graph"] for r in visible}),
        query=verification["query"],
    )


def answer_grade_vocabulary_all_examples(
    service, question: str, request: GradeVocabularyAllExamplesRequest,
) -> QAResult:
    if getattr(service, "context", None):
        service.context.grade_vocab_listing = None
    return _answer(service, question, request, offset=0)


def resume_grade_vocabulary_all_examples(
    service, question: str,
) -> QAResult | None:
    context = getattr(service, "context", None)
    pending = context.grade_vocab_listing if context else None
    if not pending:
        return None
    text = fold(" ".join((question or "").split()))
    if not _CONTINUE.fullmatch(text):
        context.grade_vocab_listing = None
        return None
    return _answer(
        service, question,
        GradeVocabularyAllExamplesRequest(
            pending["grade"], pending["volume"],
        ),
        offset=pending["next_offset"],
    )
