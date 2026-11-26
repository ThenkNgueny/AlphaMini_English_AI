"""Random, source-backed Unit sampling with per-grade quotas and follow-up scope repair.

This is distinct from random exercise sampling: it selects verified PDF Unit
headings, not exercise instructions. All selected rows retain physical
SourceDataset graph, SourceBlock and PDF page provenance.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import re
import secrets

from .entity_linker import EntityLinkingResult, link_entities
from .intent_classifier import IntentDecision
from .semantic_facets_v3 import fold
from .service import QAResult

_UNIT = re.compile(r"\bunits?\b")
_RANDOM = re.compile(r"\b(?:ngau\s+nhien|bat\s+ky|random(?:ly)?|at\s+random)\b")
_ACTION = re.compile(r"\b(?:lay|chon|pick|select|choose|give|show)\b")
_PER_GRADE = re.compile(
    r"\b(?:moi\s+(?:lop|khoi)|each\s+(?:grade|class)|per\s+(?:grade|class))\b"
)
_GRADE_RANGE = re.compile(
    r"\b(?:lop|khoi|grade|class)\s*((?:1[0-2]|[1-9]))\s*"
    r"(?:den|toi|through|to|[-–])\s*"
    r"(?:(?:lop|khoi|grade|class)\s*)?((?:1[0-2]|[1-9]))\b"
)
_GROUP_COUNT = re.compile(r"\b((?:1[0-2]|[1-9]))\s*(?:lop|khoi|grades?|classes)\b")
_UNIT_COUNT = re.compile(r"\b([1-2]?[0-9])\s*(?:random\s+)?units?\b")
_SAMPLE_SCOPE_FOLLOWUP = re.compile(
    r"^(?:moi\s+(?:lop|khoi)\s*)?"
    r"(?:(?:tuc(?:\s+la)?|nghia\s+la|y\s+la|tinh\s+la)\s*)?"
    r"(?:(?:1[0-2]|[1-9])\s*(?:lop|khoi|grades?|classes)|"
    r"(?:lop|khoi|grade|class)\s*(?:1[0-2]|[1-9])\s*"
    r"(?:den|toi|through|to|[-–])\s*"
    r"(?:(?:lop|khoi|grade|class)\s*)?(?:1[0-2]|[1-9]))$"
)
_SOURCE_BLOCK = re.compile(r"d[0-9a-z-]{10,100}\Z")


@dataclass(frozen=True)
class UnitSampleRequest:
    count: int
    per_grade: bool
    grades: tuple[int, ...] = ()
    declared_groups: int | None = None
    contextual: bool = False


def is_unit_sample_scope_followup(question: str) -> bool:
    """True only for a short scope clarification, not a new sampling request."""
    return bool(_SAMPLE_SCOPE_FOLLOWUP.fullmatch(fold(question)))


def parse_unit_sample_request(question: str, context=None) -> UnitSampleRequest | None:
    """Parse Unit sampling without mistaking 'mỗi lớp 3 Unit' for grade 3."""
    normalized = fold(question)
    if not normalized:
        return None

    # Scope-only follow-up: keep the original sample operator and per-grade
    # quota, but update how many grade levels are meant by "mỗi lớp".
    if (getattr(context, "unit_sample_last", False)
            and getattr(context, "unit_sample_per_grade", False)
            and type(getattr(context, "unit_sample_count", None)) is int
            and _SAMPLE_SCOPE_FOLLOWUP.fullmatch(normalized)):
        group = _GROUP_COUNT.search(normalized)
        if group:
            return UnitSampleRequest(
                count=context.unit_sample_count, per_grade=True,
                declared_groups=int(group.group(1)), contextual=True,
            )
        range_match = _GRADE_RANGE.search(normalized)
        if range_match:
            low, high = map(int, range_match.groups())
            if low <= high:
                return UnitSampleRequest(
                    count=context.unit_sample_count, per_grade=True,
                    grades=tuple(range(low, high + 1)), contextual=True,
                )

    if not (_UNIT.search(normalized) and _RANDOM.search(normalized)):
        return None
    per_grade = bool(_PER_GRADE.search(normalized))
    if not (_ACTION.search(normalized) or per_grade):
        return None

    amount = _UNIT_COUNT.search(normalized)
    if not amount:
        return None
    count = int(amount.group(1))
    if not 1 <= count <= 20:
        return None

    group_match = _GROUP_COUNT.search(normalized)
    declared_groups = int(group_match.group(1)) if group_match else None
    grade_range = _GRADE_RANGE.search(normalized)
    if grade_range:
        low, high = map(int, grade_range.groups())
        if low > high:
            return None
        grades = tuple(range(low, high + 1))
    else:
        # "mỗi lớp 3 Unit": the 3 belongs to the quota, not to a
        # fictitious "lớp 3". Remove only the per-grade marker before NER;
        # any separately named grade later in the sentence remains visible.
        grade_text = _PER_GRADE.sub(" ", normalized, count=1)
        grades = tuple(sorted(set(link_entities(grade_text).grades)))
    if declared_groups is not None and grades and declared_groups != len(grades):
        return None
    return UnitSampleRequest(
        count=count, per_grade=per_grade, grades=grades,
        declared_groups=declared_groups,
    )


def answer_unit_sample(service, question: str, request: UnitSampleRequest) -> QAResult:
    """Sample verified PDF Unit headings, with a quota per requested grade."""
    intent = IntentDecision(
        "SAMPLE_UNITS", 0.99, "source_verified_random_unit_sampling",
        action="sample", content_type="unit",
    )
    entities = EntityLinkingResult(
        grades=list(request.grades), content_types=["unit"],
        requested_count=request.count,
    )
    entities.all_requested = True

    def result(rows, answer, *, error=None, query=None, graphs=None):
        return QAResult(
            question=question, intent=intent, entities=entities,
            planned=None, sparql_query=query, rows=rows,
            graphs=graphs or [], answer_text=answer, error=error,
            context=service.context,
        )

    # Deliberately request the complete verified catalogue in a fresh scope.
    # Never let a previous grade/volume silently restrict a per-grade sample.
    from .source_unit_catalogue_v3 import answer_source_unit_catalogue
    catalogue_entities = EntityLinkingResult()
    catalogue_entities.all_requested = True
    catalogue = answer_source_unit_catalogue(
        service, "liệt kê tất cả các Unit",
        entities=catalogue_entities,
        intent=IntentDecision(
            "LIST_UNITS", 0.99, "source_verified_unit_catalogue",
            action="list", content_type="unit",
        ),
    )
    if catalogue.error:
        return result([], "Chưa thể lấy mẫu vì không truy xuất được danh mục Unit "
                      "đã xác minh từ PDF.", error=catalogue.error,
                      query=catalogue.sparql_query)

    distinct = {}
    for row in catalogue.rows:
        try:
            grade, volume, number, page = (
                int(row["grade"]), int(row["volume"]),
                int(row["unit_number"]), int(row["page"]),
            )
        except (KeyError, TypeError, ValueError):
            continue
        graph, block = row.get("graph"), row.get("block")
        if (not isinstance(graph, str)
                or not re.fullmatch(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}", graph)
                or not isinstance(block, str) or not _SOURCE_BLOCK.fullmatch(block)
                or not 1 <= grade <= 12 or not 1 <= volume <= 2
                or not 1 <= number <= 99 or not 1 <= page <= 9999):
            continue
        key = (grade, volume, number)
        distinct.setdefault(key, {
            "kind": "source_unit_sample", "grade": grade,
            "volume": volume, "unit_number": number,
            "unit_title": str(row.get("unit_title") or ""),
            "label": str(row.get("unit") or row.get("label") or f"Unit {number}"),
            "display_label": str(row.get("unit") or row.get("label") or f"Unit {number}"),
            "page": page, "graph": graph, "block": block,
            "source_type": "source_pdf_unit_header",
        })
    available_grades = sorted({grade for grade, _, _ in distinct})
    if not available_grades:
        return result([], "Không tìm thấy tiêu đề Unit có đủ nguồn PDF để lấy mẫu.",
                      error="verified_unit_headings_missing",
                      query=catalogue.sparql_query)

    # The graph index includes source books even when a particular book has
    # no usable Unit headings. Keep those grade levels in scope so a missing
    # class is reported instead of silently shrinking "mỗi lớp".
    corpus_grades = set(available_grades)
    try:
        index = service._graph_index()
        from .source_unit_keyword_v3 import _SOURCE
        corpus_grades = {
            int(book.grade)
            for graph in index.dataset_graphs
            if _SOURCE.fullmatch(graph)
            for book in index.dataset_books.get(graph, [])
            if type(book.grade) is int and 1 <= book.grade <= 12
        } or corpus_grades
    except (AttributeError, TypeError, ValueError):
        pass
    all_corpus_grades = sorted(corpus_grades)
    selected_grades = list(request.grades) if request.grades else all_corpus_grades
    missing_scope = sorted(set(selected_grades) - corpus_grades)
    if request.declared_groups is not None:
        expected = request.declared_groups
        actual = len(selected_grades) if request.grades else len(all_corpus_grades)
        if expected != actual:
            return result(
                [], f"Bạn yêu cầu phạm vi {expected} lớp, nhưng kho hiện có "
                f"{len(all_corpus_grades)} lớp: {', '.join(map(str, all_corpus_grades))}. "
                "Hãy nêu rõ các lớp muốn lấy mẫu.",
                error="unit_sample_grade_group_mismatch",
                query=catalogue.sparql_query,
            )
    if missing_scope:
        return result(
            [], "Không có dữ liệu sách PDF cho lớp: " + ", ".join(map(str, missing_scope)) + ".",
            error="unit_sample_scope_not_found", query=catalogue.sparql_query,
        )

    rng = secrets.SystemRandom()
    by_grade = defaultdict(list)
    for (grade, volume, number), row in distinct.items():
        if grade in selected_grades:
            by_grade[grade].append(row)

    picked = []
    missing = []
    if request.per_grade:
        for grade in selected_grades:
            candidates = sorted(
                by_grade[grade],
                key=lambda row: (row["volume"], row["unit_number"]),
            )
            if len(candidates) < request.count:
                missing.append(grade)
                take = len(candidates)
            else:
                take = request.count
            picked.extend(rng.sample(candidates, take))
    else:
        candidates = [
            row for grade in selected_grades for row in by_grade[grade]
        ]
        take = min(request.count, len(candidates))
        picked = rng.sample(candidates, take)
        if take < request.count:
            missing = selected_grades

    if not picked:
        return result([], "Không có Unit phù hợp trong phạm vi lấy mẫu.",
                      error="unit_sample_empty", query=catalogue.sparql_query)

    if request.per_grade:
        total_expected = request.count * len(selected_grades)
        header = (
            f"Đã chọn ngẫu nhiên **{len(picked)}/{total_expected} Unit** "
            f"(mỗi lớp {request.count} Unit) trong **{len(selected_grades)} lớp** "
            f"({', '.join(map(str, selected_grades))})."
        )
    else:
        header = (
            f"Đã chọn ngẫu nhiên **{len(picked)}/{request.count} Unit** "
            f"trong {len(selected_grades)} lớp ({', '.join(map(str, selected_grades))})."
        )
    lines = [header, "Các Unit được chọn từ tiêu đề có nguồn PDF đã xác minh:"]
    if request.per_grade:
        for grade in selected_grades:
            rows = [row for row in picked if row["grade"] == grade]
            lines.append(f"\n**Lớp {grade} ({len(rows)} Unit):**")
            for row in rows:
                label = row["label"]
                if not row["unit_title"]:
                    label += " (chưa xác minh tên bài)"
                lines.append(
                    f"- {label} — Tập {row['volume']}, bắt đầu ở trang PDF {row['page']}."
                )
    else:
        for row in picked:
            label = row["label"]
            if not row["unit_title"]:
                label += " (chưa xác minh tên bài)"
            lines.append(
                f"- **Lớp {row['grade']}**, {label} — Tập {row['volume']}, "
                f"trang PDF {row['page']}."
            )
    if missing:
        lines.append(
            "\nChưa đủ số lượng Unit ở lớp: " + ", ".join(map(str, missing)) +
            ". Không lấy bù Unit từ lớp khác."
        )
    lines.append(
        "\nMỗi kết quả có nguồn đối chiếu tại mục **Truy vấn & nguồn dữ liệu** "
        "(graph, SourceBlock và trang PDF)."
    )

    if service.context is not None:
        ctx = service.context
        ctx.unit_sample_last = True
        ctx.unit_sample_count = request.count
        ctx.unit_sample_per_grade = request.per_grade
        ctx.unit_sample_grades = list(selected_grades)
        ctx.unit_sample_declared_groups = len(selected_grades)
        ctx.unit_count_last = False
        ctx.grade = selected_grades[0] if len(selected_grades) == 1 else None
        ctx.volume = None
        ctx.unit = None
        ctx.lesson = None
        ctx.book_mentions = []

    return result(
        picked, "\n".join(lines),
        error="unit_sample_incomplete" if missing else None,
        query=catalogue.sparql_query,
        graphs=sorted({row["graph"] for row in picked}),
    )
