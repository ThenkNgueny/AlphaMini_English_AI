"""Reverse lookup: identify *which* Global Success Unit/grade owns a title.

Data-driven by source-verified Fuseki Unit headings for all published books.
No production title->grade mapping, no ungrounded fuzzy/LLM guessing.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .entity_linker import EntityLinkingResult, link_entities
from .intent_classifier import IntentDecision
from .service import QAResult
from .source_unit_title_v3 import _fold, _NUMBERED_UNIT
from .source_unit_keyword_v3 import _SOURCE, _BLOCK

# Quoted titles are preferred and compared by full normalized equality;
# informal titles can be recovered from common Vietnamese lead-in frames.
_QUOTES = re.compile(r'["“]([^"”\n]{2,110})["”]|[‘\u0027]([^’\u0027\n]{3,110})[’\u0027]')
_TITLE_BEFORE = re.compile(
    r"^(?:(?:ten|tua de|tieu de|bai|bai hoc)\s+)?"
    r"(?P<title>[a-z][a-z0-9 '\-]{2,110}?)\s+"
    # 'nam' by itself may be part of Viet Nam, a real Unit heading.
    # A relationship verb needs its syntactic complement, not a keyword.
    r"(?:la\s+(?:unit|bai|lesson)|"
    r"thuoc\s+(?:sach\s+)?(?:lop|khoi|grade|class|unit|bai)|"
    r"nam\s+(?:o|trong)\b|"
    r"o\s+(?:sach|lop|grade|class)\b|"
    r"duoc\s+(?:day|hoc)\b)",
)
_TITLE_AFTER = re.compile(
    r"\b(?:co ten|ten la|tua de la|tieu de la|called|named)\s+"
    r"(?:la\s+)?(?P<title>[^?!]{2,110})",
)
_NEGATIVE_TASK = re.compile(
    r"\b(?:tu vung|tu nao|nhung tu|nghia|phat am|ipa|"
    r"vi du|cau vi du|grammar|ngu phap|"
    r"how many|bao nhieu|dem|count|"
    r"word\s+appears|words?|xuat hien|chua\s+tu)\b"
)
_QUESTION_TYPE = re.compile(
    r"\b(?:unit|bai|bai hoc|lesson|lop|khoi|grade|class)\b"
)
_NUMBER_QUESTION = re.compile(
    r"(?:\b(?:unit|bai|bai hoc|lesson|lop|khoi|grade|class)\s*"
    r"(?:so\s*)?(?:nao|may|gi|number|what|which)\b|"
    r"\b(?:which|what)\s+(?:grade|class|unit|lesson)\b|"
    r"\b(?:unit|grade|class)\s+number\b|"
    r"\b(?:ten|tieu de|tua de)\s+(?:bai|unit)\s+"
    r"(?:nao|gi)\b|"
    r"\b(?:lop|grade|class)\s+(?:nao|may)\b|"
    r"\bcho\s+biet\b.+\b(?:lop|unit)\b)"
)
# Independent requested outcome beyond identification: a grounded Unit overview.
# Classify the *question text*, not text inside quoted Unit-title strings.
_OVERVIEW_TASK = re.compile(
    r"\b(?:day\s+(?:hoc\s+)?(?:ve\s+)?(?:dieu\s+|cai\s+|nhung\s+)?(?:gi|nao)|"
    r"day\s+ve|hoc\s+ve\s+(?:(?:cai|dieu|ieu|nhung)\s+)?(?:gi|nao)|"
    r"hoc\s+(?:ve\s+)?(?:gi|nhung\s+gi)|"
    r"(?:noi|de\s+cap)\s+ve\s+(?:(?:cai|dieu|ieu)\s+)?gi|"
    r"noi\s+dung|chu\s+de|trong\s+tam|muc\s+tieu|kien\s+thuc|"
    r"tom\s+tat|giai\s+thich|"
    r"what\s+(?:is|does).{0,45}\s+about|"
    r"what\s+(?:does|do).{0,45}\s+teach|"
    r"what\s+(?:do|can).{0,45}\s+learn|"
    r"teaches?\s+(?:what|about)|main\s+(?:topic|content)|"
    r"learning\s+(?:goals|objectives)|explain\s+(?:the\s+)?(?:unit|lesson)|"
    r"tu\s+vung|vocabulary|ngu\s+phap|grammar|mau\s+cau|"
    r"vi\s+du|examples?|example\s+sentences?)\b"
)


def _needs_overview(question: str) -> bool:
    without_titles = _QUOTES.sub(" ", question)
    from .semantic_facets_v3 import fold as fold_vi
    return bool(_OVERVIEW_TASK.search(fold_vi(without_titles)))
_STOPWORDS = {
    "unit", "grade", "class", "book", "lesson", "name", "title", "which",
    "what", "there", "about", "schoolbook",
}
_SHORT_PREFIXES = {"the", "a", "an"}


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _fold(text))


# The title and the task can appear in one unquoted sentence:
# "At the street market học về cái gì, và là Unit mấy của lớp mấy?"
# Strip a *complete interrogative* (never a bare word like "school") so the
# exact title can still be validated by the source catalogue.
_TITLE_TASK_AFTER = re.compile(
    r"\s+(?:(?:hoc|day(?:\s+hoc)?)\s+ve\s+"
    r"(?:(?:cai|dieu|ieu|nhung)\s+)?(?:gi|nao)|"
    r"(?:hoc|day)\s+(?:noi\s+dung\s+)?gi|"
    r"(?:noi|de\s+cap)\s+ve\s+(?:(?:cai|dieu|ieu)\s+)?gi|"
    r"co\s+noi\s+dung\s+(?:gi|nhu\s+the\s+nao)|"
    r"what\s+(?:is|does)\s+it\s+(?:about|teach))\b"
)


def _safe_title_candidate(value: str) -> str | None:
    value = " ".join(_fold(value).split())
    value = _TITLE_TASK_AFTER.split(value, maxsplit=1)[0].strip()
    # Strip a trailing grade interrogative after an unquoted heading,
    # preserving only the actual named title for exact source matching.
    value = re.split(
        r"\s+(?:thuoc|nam|o)\s+(?:trong\s+)?(?:sach\s+)?"
        r"(?:lop|khoi|grade|class)\b", value, maxsplit=1,
    )[0]
    if not value or len(value) > 110 or len(value) < 3:
        return None
    parts = value.split()
    if len(parts) > 12 or all(part in _STOPWORDS for part in parts):
        return None
    if _NUMBERED_UNIT.search(value) or re.search(r"\b(?:lop|grade)\s*\d", value):
        return None
    return value


@dataclass(frozen=True)
class ReverseUnitTitleRequest:
    explicit_titles: tuple[str, ...] = ()
    unquoted_title: str | None = None
    include_overview: bool = False


def parse_reverse_unit_title_request(question: str) -> ReverseUnitTitleRequest | None:
    """Narrow reverse-title intent gate, independent of actual catalogue names.

    Unit N, vocabulary occurrences, counts, and ordinary title descriptions
    remain with their existing handlers. The source determines title matches.
    """
    if not question or not 5 <= len(question.strip()) <= 450:
        return None
    normalized = _fold(question)
    overview = _needs_overview(question)
    has_quoted_title = bool(_QUOTES.search(question))
    # A multi-goal title question must not be swallowed by a single-intent
    # parser. Also support quoted 'X dạy về điều gì?' without a grade number.
    if (_NUMBERED_UNIT.search(question) or
            (not _QUESTION_TYPE.search(normalized)
             and not (overview and has_quoted_title))):
        return None
    lexical_lookup = bool(_NEGATIVE_TASK.search(normalized))
    # A *named Unit* can be asked with several independent facets (Unit,
    # grade, vocabulary, grammar, examples). Do not hijack ordinary lexical
    # occurrence questions like: Từ "red" ở các Unit nào?
    is_named_multifacet = (
        has_quoted_title and overview
        and bool(_NUMBER_QUESTION.search(normalized))
        and bool(re.search(
            r"\b(?:unit|bai|lop|grade|class)\s+(?:may|nao|number)\b",
            normalized))
        and not re.search(r"\b(?:xuat\s+hien|chua\s+tu|word\s+appears)\b",
                          normalized)
    )
    if (lexical_lookup and not is_named_multifacet) or not (
        _NUMBER_QUESTION.search(normalized) or (overview and has_quoted_title)
    ):
        return None

    quoted = []
    for match in _QUOTES.finditer(question):
        value = _safe_title_candidate(match.group(1) or match.group(2))
        if value and value not in quoted:
            quoted.append(value)
    if quoted:
        return ReverseUnitTitleRequest(tuple(quoted), include_overview=overview)

    # Prefer bounded candidate spans to matching incidental words in a query.
    for pattern in (_TITLE_AFTER, _TITLE_BEFORE):
        match = pattern.search(normalized)
        if match:
            candidate = _safe_title_candidate(match.group("title"))
            if candidate:
                return ReverseUnitTitleRequest(unquoted_title=candidate,
                                               include_overview=overview)

    # The named phrase may occur after an English interrogative frame
    # ("Which unit is ... in?"). A full verified heading, NOT a partial
    # substring, must match inside this question later.
    return ReverseUnitTitleRequest(include_overview=overview)


def _title_matches(question: str, request: ReverseUnitTitleRequest,
                   source_rows: list[dict]) -> list[dict]:
    """Pure exact-match resolver; accepts any source-validated Unit catalogue."""
    whole = " " + _fold(question) + " "
    named_titles = request.explicit_titles or (
        (request.unquoted_title,) if request.unquoted_title else ()
    )
    candidates = []
    for row in source_rows:
        raw_title = str(row.get("unit_title") or "").strip()
        title = _fold(raw_title)
        if not title or not _compact(title):
            continue
        if named_titles:
            matched = any(_compact(title) == _compact(name)
                          for name in named_titles)
        else:
            # Boundaries avoid 'traffic' matching 'traffic lights', and
            # skip tiny single-word Unit names in unconstrained questions.
            matched = (
                (len(title) >= 5 and title not in _STOPWORDS)
                and (" " + title + " ") in whole
            )
        if matched:
            candidates.append(row)
    # Source-driven recovery when a new wording left interrogative text
    # attached to an unquoted title candidate. Match the ENTIRE verified
    # heading as consecutive whole words in the user's question; never
    # guess a title, grade, or Unit from fuzzy keyword overlap.
    if not candidates and request.unquoted_title and not request.explicit_titles:
        grounded = []
        padded = " " + _fold(question) + " "
        for row in source_rows:
            title = _fold(str(row.get("unit_title") or ""))
            if (len(title) >= 5 and title not in _STOPWORDS
                    and (" " + title + " ") in padded):
                grounded.append(row)
        if grounded:
            # Prefer the longest full title to a shorter heading nested
            # inside it; preserve ALL books sharing that complete title.
            longest = max(len(_compact(x["unit_title"])) for x in grounded)
            candidates = [
                row for row in grounded
                if len(_compact(row["unit_title"]))==longest
            ]
    # Some natural unquoted frames prepend a descriptive label, e.g.
    # 'Tên Unit X thuộc lớp nào?' or 'Tựa đề của bài X ở lớp nào?'.
    # Only remove recognized *question framing* in this fallback; still
    # require the ENTIRE source heading rather than partial word overlap.
    if not candidates and request.unquoted_title and not request.explicit_titles:
        framing = {'ten', 'bai', 'unit', 'tua', 'de', 'e', 'tieu', 'cua', 'hoc'}
        words = _fold(request.unquoted_title).split()
        removed = 0
        while words and words[0] in framing and removed < 5:
            words.pop(0)
            removed += 1
        if removed and words:
            needle = _compact(' '.join(words))
            candidates = [
                row for row in source_rows
                if len(needle) >= 5 and needle == _compact(row.get('unit_title', ''))
            ]
    # When no explicit title span is found, prefer a *complete longest*
    # heading over shorter headings nested inside it.
    if candidates and not request.explicit_titles and not request.unquoted_title:
        length = max(len(_compact(str(r["unit_title"]))) for r in candidates)
        candidates = [r for r in candidates
                      if len(_compact(str(r["unit_title"]))) == length]
    return candidates


def answer_reverse_unit_title(service, question: str,
                              request: ReverseUnitTitleRequest, *,
                              selected_keys: tuple[tuple[str, int], ...] | None = None
                              ) -> QAResult:
    """Read-only reverse title -> unit/grade/volume/page with full provenance."""
    from .source_unit_catalogue_v3 import answer_source_unit_catalogue

    intent = IntentDecision(
        "FIND_UNIT_BY_TITLE", 0.99, "exact_verified_unit_header_inverse_lookup",
        action="lookup", content_type="unit",
    )
    entities = link_entities(question)
    index = service._graph_index()

    def pack(rows: list[dict], answer: str, *, error=None, query=None,
             intent_override=None) -> QAResult:
        return QAResult(
            question=question, intent=intent_override or intent,
            entities=entities, planned=None,
            sparql_query=query, rows=rows,
            graphs=sorted({row["graph"] for row in rows}),
            answer_text=answer, error=error, context=service.context,
        )

    if len(entities.volumes) > 1 or len(entities.grades) > 1:
        return pack([], "Vui lòng chọn một lớp/tập hoặc bỏ điều kiện lớp "
                    "để tìm tên bài trong toàn bộ 12 lớp.",
                    error="ambiguous_reverse_title_scope")

    scope = EntityLinkingResult()
    scope.all_requested = True
    scope.grades = list(entities.grades)
    scope.volumes = list(entities.volumes)
    # IMPORTANT: natural 'lớp nào/lớp mấy' has no grade number; catalogue
    # shouldn't reject it as a missing-grade reference. Use an independent
    # canonical query string for the source catalogue, not the raw question.
    catalogue = answer_source_unit_catalogue(
        service, "Liệt kê tất cả các Unit có nguồn PDF", entities=scope,
        intent=IntentDecision("LIST_UNITS", 0.99, "inverse_title_source_lookup"),
    )
    if catalogue.error:
        return pack(
            [], "Chưa thể xác minh danh mục Unit từ Fuseki: "
            + catalogue.answer_text,
            error=catalogue.error, query=catalogue.sparql_query,
        )

    matched = _title_matches(question, request, catalogue.rows)
    found = []
    for row in matched:
        graph = str(row.get("graph") or "")
        block = str(row.get("block") or "")
        try:
            grade = int(row["grade"])
            volume = int(row["volume"])
            unit = int(row["unit_number"])
            page = int(row["page"])
        except (KeyError, TypeError, ValueError):
            continue
        if (not _SOURCE.fullmatch(graph) or graph not in index.dataset_graphs
                or not _BLOCK.fullmatch(block) or page <= 0
                or not 1 <= grade <= 12 or unit <= 0
                or (entities.grades and grade not in entities.grades)
                or (entities.volumes and volume not in entities.volumes)):
            continue
        books = index.dataset_books.get(graph, [])
        if len(books) != 1 or books[0].grade != grade or books[0].volume != volume:
            continue
        found.append({
            "kind": "verified_source_unit_title",
            "unit_title": str(row["unit_title"]),
            "unit_number": str(unit), "unit": f"Unit {unit}",
            "grade": str(grade), "volume": str(volume), "page": str(page),
            "label": f"Unit {unit} – {row['unit_title']}",
            "graph": graph, "block": block,
            "source_type": "source_pdf_unit_header",
        })
    found.sort(key=lambda r: (
        int(r["grade"]), int(r["volume"]), int(r["unit_number"])))
    unique = {
        (r["graph"], r["unit_number"]): r for r in found
    }
    found = list(unique.values())

    if not found:
        title = (", ".join(f"“{x}”" for x in request.explicit_titles)
                 or request.unquoted_title or "tên bài bạn hỏi")
        return pack(
            [], f"Chưa tìm thấy Unit có tiêu đề {title} trong các sách "
            "Global Success được xác minh từ PDF. "
            "Hãy kiểm tra cách viết tên bài hoặc nêu lớp/tập cụ thể.",
            error="reverse_unit_title_not_found", query=catalogue.sparql_query,
        )

    if selected_keys is not None:
        # A short follow-up is revalidated against today's Fuseki catalogue.
        # Never execute an option just because it existed in an old chat.
        requested = set(selected_keys)
        found = [row for row in found
                 if (row['graph'], int(row['unit_number'])) in requested]
        if len(found) != len(requested):
            if service.context is not None:
                service.context.unit_title_pending = None
            return pack(
                [], "Danh mục Unit đã thay đổi nên không thể xác minh lại "
                "lựa chọn trước. Vui lòng hỏi lại tên bài.",
                error="stale_unit_title_choice", query=catalogue.sparql_query,
            )

    if len(found) > 1 and selected_keys is None:
        # Don't silently choose the user's last grade. Keep the original
        # multi-facet request and the source-backed options in THIS session.
        # No template knows which textbooks may share any title.
        if len(found) > 24:
            return pack(
                found[:24], "Có quá nhiều sách trùng tiêu đề; vui lòng "
                "bổ sung lớp hoặc tập để thu hẹp kết quả.",
                error="too_many_title_matches", query=catalogue.sparql_query,
            )
        title = (request.explicit_titles[0] if request.explicit_titles
                 else request.unquoted_title or found[0]["unit_title"])
        if service.context is not None:
            service.context.unit_title_pending = {
                "v": 1, "title": str(title)[:110],
                "include_overview": bool(request.include_overview),
                "choices": [{
                    "graph": row["graph"], "block": row["block"],
                    "unit_title": row["unit_title"],
                    "grade": int(row["grade"]),
                    "volume": int(row["volume"]),
                    "unit_number": int(row["unit_number"]),
                    "page": int(row["page"]),
                } for row in found],
            }
        lines = [
            f"Tên bài “{title}” khớp với {len(found)} Unit trong "
            "các sách Global Success. Bạn muốn chọn nguồn nào?"
        ]
        for index, row in enumerate(found, 1):
            lines.append(
                f"{index}. **Lớp {row['grade']} – Tập {row['volume']} – "
                f"Unit {row['unit_number']} ({row['unit_title']})** "
                f"— PDF trang {row['page']}."
            )
        lines.append(
            f"{len(found) + 1}. **Cả {len(found)} kết quả** — "
            "tìm hiểu từng Unit và đối chiếu."
        )
        if request.include_overview:
            lines.append(
                "Sau khi bạn chọn, AlphaMini sẽ trả lời cả **Unit/lớp/tập** "
                "và **nội dung bài dạy** dựa trên nguồn PDF."
            )
        lines.append(
            "Hãy trả lời bằng số lựa chọn, tên lớp (ví dụ: “lớp 5”), "
            "hoặc “cả hai”/“tất cả”."
        )
        return pack(
            found, "\n".join(lines),
            query=catalogue.sparql_query,
            intent_override=IntentDecision(
                "CLARIFICATION_NEEDED", .99, "verified_ambiguous_unit_title",
                action="clarify", content_type="unit",
            ),
        )

    if service.context is not None:
        service.context.unit_title_pending = None

    # A question can request more than one fact: identity/number/grade and
    # pedagogical overview. Resolve title once, then delegate each verified
    # Unit to the SAME Unit Understanding pipeline as the normal QA route.
    descriptions = []
    evidence_rows = list(found)
    evidence_graphs = {row["graph"] for row in found}
    unit_queries = []
    for row in found:
        descriptions.append(
            f"**“{row['unit_title']}” — Unit {row['unit_number']}, "
            f"Tiếng Anh lớp {row['grade']}, tập {row['volume']}** "
            f"(bắt đầu trang PDF {row['page']})."
        )
        if not request.include_overview:
            continue
        from .source_unit_title_v3 import UnitTitleRequest, answer_unit_by_title
        scoped_question = (
            f"Unit {row['unit_number']} lớp {row['grade']} "
            f"tập {row['volume']} dạy về điều gì?"
        )
        detail = answer_unit_by_title(
            service, scoped_question,
            UnitTitleRequest(int(row["unit_number"]), topic_question=True),
        )
        # The separate intent's KB evidence must resolve to EXACTLY the
        # previously selected registered source. Never attach cross-book
        # or approximate RAG passages to a deterministic Unit-title lookup.
        if (detail.error or set(detail.graphs) != {row["graph"]}
                or not detail.rows):
            descriptions.append(
                "**Nội dung dạy học:** Chưa đủ SourceBlock được xác minh "
                "để mô tả bài này. Không suy đoán từ tên Unit."
            )
            continue
        descriptions.append(detail.answer_text)
        evidence_rows.extend(detail.rows)
        evidence_graphs.update(detail.graphs)
        if detail.sparql_query:
            unit_queries.append(detail.sparql_query)

    if len(found) > 1 and service.context is not None:
        # Never promote the last of several selected books into the dialogue
        # anchor: 'cả hai' contains no single grade/Unit referent.
        service.context.grade = None
        service.context.volume = None
        service.context.unit = None
        service.context.lesson = None

    provenance = (
        "Nguồn: tiêu đề Unit và nội dung được đối chiếu với SourceBlock "
        "trong Knowledge Base. Phần diễn giải nội dung cần giáo viên rà soát."
        if request.include_overview else
        "Nguồn: tiêu đề Unit được xác minh bằng SourceBlock trong KB."
    )
    answer = "\n\n".join(descriptions) + "\n" + provenance
    # A multi-Unit answer has multiple independently executed SELECTs; don't
    # present their concatenation as one executable SPARQL query.
    query = (unit_queries[0] if len(unit_queries) == 1
             else catalogue.sparql_query if not unit_queries else None)
    result = pack(evidence_rows, answer, query=query)
    result.graphs = sorted(evidence_graphs)
    return result


def resume_pending_unit_title(service, question: str) -> QAResult | None:
    """Resolve the user's selected source, then resume ALL requested facets.

    Selection is a one-turn continuation of verified choices. A genuinely new
    question cancels the pending selection and follows the normal NLU router.
    """
    from .semantic_facets_v3 import fold
    context = getattr(service, 'context', None)
    pending = context.unit_title_pending if context else None
    if not pending:
        return None

    text = fold((question or "").strip())
    # A new title/Unit question overrides, rather than inheriting, the
    # previous unresolved disambiguation.
    if parse_reverse_unit_title_request(question) is not None or len(text) > 90:
        context.unit_title_pending = None
        return None

    options = pending["choices"]
    selected = []
    whole = bool(re.fullmatch(
        r"(?:ca\s*(?:hai|ba|\d+)|ca\s*(?:\d+)\s*(?:ket\s*qua|unit)|"
        r"tat\s*ca|xem\s*ca\s*(?:hai|\d+)|"
        r"(?:chon|xem|lay|muon)\s*(?:ca|tat\s*ca)(?:\s*(?:hai|\d+))?|"
        r"both|all|all\s*(?:of\s*them|options)|"
        r"option\s*\d+\s*(?:and|va)\s*\d+)",
        text,
    ))
    if whole:
        selected = list(options)
    else:
        match = re.fullmatch(
            r"(?:(?:chon|lay|xem|muon|so|muc|phuong\s*an|option|"
            r"lua\s*chon)\s*)?(\d{1,2})(?:\s*(?:nhe|di|thoi))?",
            text,
        )
        if match:
            index = int(match.group(1))
            if 1 <= index <= len(options):
                selected = [options[index - 1]]
            elif index == len(options) + 1:
                selected = list(options)
        else:
            grade_match = re.fullmatch(
                r"(?:(?:chon|xem|lay|muon|sach|cua)\s*)?"
                r"(?:lop|khoi|grade|class)\s*(1[0-2]|[1-9])"
                r"(?:\s*(?:tap|volume|vol|book)\s*([12]))?"
                r"(?:\s*(?:nhe|di|thoi))?",
                text,
            )
            if grade_match:
                grade = int(grade_match.group(1))
                volume = (int(grade_match.group(2))
                          if grade_match.group(2) else None)
                selected = [
                    opt for opt in options if opt["grade"] == grade
                    and (volume is None or opt["volume"] == volume)
                ]
            else:
                unit_match = re.fullmatch(
                    r"(?:unit|bai\s*hoc|bai)\s*(\d{1,2})", text,
                )
                if unit_match:
                    selected = [
                        opt for opt in options
                        if opt["unit_number"] == int(unit_match.group(1))
                    ]

    if not selected:
        # A user may switch to a different question. Retain the options
        # only for a clearly selection-like utterance, otherwise clear them.
        # An explicit new information request, even if it starts with 'lớp',
        # is NOT an invalid option. Let the regular NLU process it.
        if (len(text.split()) > 5 or '?' in question
                or re.search(r"\b(?:bao\s+nhieu|how\s+many|list|liet\s+ke|"
                             r"tu\s+vung|ngu\s+phap|noi\s+dung|"
                             r"meaning|vocabulary|grammar)\b", text)):
            context.unit_title_pending = None
            return None
        if re.match(r"^(?:chon|lua\s*chon|so|muc|option|lop|grade|"
                    r"cai|ca|both|all|tat\s*ca)\b", text):
            return QAResult(
                question=question,
                intent=IntentDecision(
                    "CLARIFICATION_NEEDED", .99, "invalid_unit_title_choice",
                    action="clarify", content_type="unit"),
                entities=link_entities(question), planned=None,
                sparql_query=None, rows=[], graphs=[],
                answer_text=(
                    f"Chưa xác định được lựa chọn. Hãy chọn từ 1 đến "
                    f"{len(options)}, chọn {len(options) + 1} để xem tất cả, "
                    "hoặc ghi rõ lớp/tập."
                ),
                error=None, context=context,
            )
        context.unit_title_pending = None
        return None

    # Derive a typed query from the ORIGINAL verified title, not the
    # (usually one-token) follow-up. Re-fetch every option from current KB.
    request = ReverseUnitTitleRequest(
        explicit_titles=tuple(dict.fromkeys(
            option["unit_title"] for option in selected
        )),
        include_overview=(pending["include_overview"]
                          or _needs_overview(question)),
    )
    keys = tuple((option["graph"], option["unit_number"])
                 for option in selected)
    return answer_reverse_unit_title(
        service, question, request, selected_keys=keys,
    )
