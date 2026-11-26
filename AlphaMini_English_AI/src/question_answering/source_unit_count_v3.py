"""Count verified textbook Units across one, multiple or all grade levels.

This route is about the *collection cardinality*, not 'count N words/blocks in
Unit x'. Scope and target are separate:
  - "bao nhiêu Unit lớp 3": grade=3, both volumes
  - "bao nhiêu Unit của 5 lớp": all five grade levels (not grade 5)
  - "5 cuốn sách" in this user's corpus: all five grade levels IF those
    five grade levels really exist; explicitly disclose the number of PDFs
  - "tất cả trong 5 lớp" after counting Units: update the count scope.

The count is always derived from SOURCE-VERIFIED Unit headings in Fuseki,
deduplicated by (grade, volume, Unit number). There are no hardcoded totals.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import re
import unicodedata

from .entity_linker import EntityLinkingResult
from .intent_classifier import IntentDecision
from .service import QAResult


def _fold(value: str) -> str:
    text = unicodedata.normalize("NFD", value.casefold())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return " ".join(text.replace("đ", "d").split())


_UNIT = re.compile(r"\b(?:units?|bai\s+hoc)\b")
_COUNT = re.compile(
    r"\b(?:bao\s+nhieu|dem|tong\s+(?:cong|so)|so\s+luong|"
    r"how\s+many|count|number\s+of|total\s+number|"
    r"co\s+tat\s+ca\s+bao\s+nhieu)\b"
)
_ALL = re.compile(
    r"\b(?:tat\s+ca|toan\s+bo|moi|ca|all|entire|"
    r"across\s+all|all\s+grades|all\s+classes)\b"
)
_GROUP_COUNT = re.compile(r"\b([1-9][0-9]?)\s*(?:lop|khoi|grades?|classes)\b")
_BOOK_COUNT = re.compile(r"\b([1-9][0-9]?)\s*(?:cuon\s+sach|quyen\s+sach|books?)\b")
_GRADE = re.compile(r"\b(?:lop|khoi|grade|class)\s*((?:1[0-2]|[1-9]))\b")
_GRADE_RANGE = re.compile(
    r"\b(?:lop|khoi|grade|class)\s*((?:1[0-2]|[1-9]))\s*"
    r"(?:den|toi|through|to|[-–])\s*"
    r"(?:(?:lop|khoi|grade|class)\s*)?((?:1[0-2]|[1-9]))\b"
)
_VOLUME = re.compile(r"\b(?:tap|quyen|volume|vol)\s*([12])\b")
_FOLLOWUP = re.compile(
    r"^(?:(?:tat\s+ca|toan\s+bo|ca|het|chi|thoi|"
    r"tinh|lay|cho\s+tui|cho\s+toi)\s+)?"
    r"(?:trong|o|cua|cho|qua|ca|tat\s+ca\s+trong)?\s*"
    r"(?:\d+\s*(?:lop|khoi|grades?|classes)|"
    r"(?:cac|moi|tat\s+ca)\s*(?:lop|khoi|grades?|classes)|"
    r"(?:lop|khoi|grade|class)\s*(?:1[0-2]|[1-9]))"
    r"(?:\s*(?:thoi|nhe|nha|chu|do))?[?.!]*$"
)
_SCOPE_TOTAL = re.compile(r"\b(?:tong\s+(?:cong|so)|tat\s+ca|toan\s+bo)\b")


@dataclass(frozen=True)
class SourceUnitCountRequest:
    grades: tuple[int, ...] = ()
    volumes: tuple[int, ...] = ()
    all_grades: bool = False
    declared_groups: int | None = None
    declared_books: int | None = None
    contextual: bool = False


def parse_source_unit_count(question: str, context=None) -> SourceUnitCountRequest | None:
    """Parse a typed COUNT target independently of inherited grade/volume."""
    folded = _fold(question)
    if not folded:
        return None
    unit_count = bool(_UNIT.search(folded) and _COUNT.search(folded))
    contextual = (
        not unit_count
        and bool(getattr(context, "unit_count_last", False))
        and bool(_FOLLOWUP.fullmatch(folded))
    )
    if not unit_count and not contextual:
        return None
    grade_range = _GRADE_RANGE.search(folded)
    if grade_range:
        low, high = map(int, grade_range.groups())
        grades = tuple(range(low, high+1)) if low <= high else ()
    else:
        grades = tuple(dict.fromkeys(int(x) for x in _GRADE.findall(folded)))
    volumes = tuple(dict.fromkeys(int(x) for x in _VOLUME.findall(folded)))
    group_counts = [int(x) for x in _GROUP_COUNT.findall(folded)]
    book_counts = [int(x) for x in _BOOK_COUNT.findall(folded)]
    # "5 lớp" is a cardinality of grade groups. "lớp 5" selects grade 5.
    # A named grade always wins over generic "all"; e.g. 'tất cả lớp 3'.
    explicitly_all = (
        bool(group_counts or book_counts)
        or bool(_ALL.search(folded)) and not grades
        or bool(_SCOPE_TOTAL.search(folded)) and not grades
    )
    # If the utterance says "tất cả trong 5 lớp" and the old grade is 3,
    # NEVER inherit grade 3: it names the corpus level explicitly.
    return SourceUnitCountRequest(
        grades=grades, volumes=volumes, all_grades=explicitly_all,
        declared_groups=group_counts[0] if group_counts else None,
        declared_books=book_counts[0] if book_counts else None,
        contextual=contextual,
    )


def answer_source_unit_count(service, question: str,
                             request: SourceUnitCountRequest) -> QAResult:
    """Derive cardinalities from Fuseki headings; do not use the legacy
    COUNT_UNITS_BY_GRADE planner, which omitted some book volumes."""
    from .source_unit_catalogue_v3 import answer_source_unit_catalogue
    intent = IntentDecision("COUNT", .99, "verified_source_unit_count",
                            action="count", content_type="unit")
    entities = EntityLinkingResult()
    entities.all_requested = True

    def result(answer, *, error=None, rows=None, graphs=None, query=None):
        return QAResult(
            question=question, intent=intent, entities=entities,
            planned=None, sparql_query=query, rows=rows or [],
            graphs=graphs or [], answer_text=answer,
            error=error, context=service.context,
        )

    # The authoritative catalogue resolves ALL physical source graphs,
    # verifies heading RDF SourceBlocks and unit boundaries, and dedups.
    # Use fresh entities to prevent the previous turn's grade from leaking
    # into a corpus-wide query.
    listing = answer_source_unit_catalogue(
        service, "liệt kê tất cả các Unit", entities=entities,
        intent=IntentDecision("LIST_UNITS", .99,
                              "verified_source_unit_catalogue", action="list"),
    )
    if listing.error:
        return result(
            "Không đếm được Unit vì kho dữ liệu chưa xác minh đầy đủ "
            "các tiêu đề bài học trong Fuseki.",
            error=listing.error,
        )

    distinct = {}
    for row in listing.rows:
        if not row.get("graph") or not row.get("block") or not row.get("page"):
            continue
        try:
            g, v, n = (int(row["grade"]), int(row["volume"]),
                       int(row["unit_number"]))
        except (ValueError, KeyError, TypeError):
            continue
        distinct.setdefault((g, v, n), row)
    available_grades = sorted({g for g, _, _ in distinct})
    if not available_grades:
        return result("Không tìm thấy Unit có nguồn hợp lệ.",
                      error="verified_unit_headings_missing")

    # A number of grade levels is NOT a grade number.
    if (request.declared_groups is not None
            and request.declared_groups != len(available_grades)):
        return result(
            f"Kho hiện có dữ liệu của {len(available_grades)} lớp "
            f"({', '.join(map(str, available_grades))}), không xác minh được "
            f"phạm vi '{request.declared_groups} lớp'. "
            "Hãy nêu rõ các lớp muốn tính.",
            error="grade_group_count_mismatch",
        )
    if (request.declared_books is not None
            and request.declared_books != len(available_grades)):
        return result(
            f"Bạn hỏi {request.declared_books} cuốn sách, nhưng kho có "
            f"{len(available_grades)} khối lớp, gồm nhiều tập PDF. "
            "Hãy cho biết tên các sách/lớp cần tính.",
            error="ambiguous_book_group_count",
        )

    selected_grades = (
        set(request.grades)
        if request.grades else
        set(available_grades) if request.all_grades else
        {service.context.grade}
        if service.context is not None and
           service.context.grade in available_grades else
        set(available_grades)
    )
    # An explicit corpus request must not inherit a previous volume either.
    selected_volumes = (
        set(request.volumes) if request.volumes else
        None if request.all_grades or request.grades else
        {service.context.volume}
        if service.context is not None and service.context.volume is not None
        and selected_grades != set(available_grades) else None
    )
    included = [row for (g, v, n), row in sorted(distinct.items())
                if g in selected_grades
                and (selected_volumes is None or v in selected_volumes)]
    if not included:
        return result("Không tìm thấy Unit có nguồn PDF trong phạm vi đã chọn.",
                      error="source_unit_count_scope_empty")

    # By-grade/volume matrix from real verified PDF headers, not memorized
    # totals or the stale TongHop-only catalogue graph.
    by_grade_volume = defaultdict(int)
    books = defaultdict(list)
    for row in included:
        grade, vol = int(row["grade"]), int(row["volume"])
        by_grade_volume[grade, vol] += 1
        books[(grade, vol)].append(row)
    is_all = selected_grades == set(available_grades) and selected_volumes is None
    scope = (
        f"tất cả {len(available_grades)} lớp "
        f"({', '.join(map(str, available_grades))})" if is_all
        else ("lớp " + str(next(iter(selected_grades)))
              if len(selected_grades) == 1 else
              "các lớp " + ", ".join(map(str, sorted(selected_grades))))
    )
    if selected_volumes is not None:
        scope += ", tập " + ", ".join(map(str, sorted(selected_volumes)))
    lines = [
        f"Tổng cộng **{len(included)} Unit** trong {scope} "
        "của bộ sách Global Success (đếm từ tiêu đề Unit có nguồn PDF)."
    ]
    grade_counts = defaultdict(int)
    for (grade, volume), count in by_grade_volume.items():
        grade_counts[grade] += count
    for grade, total in sorted(grade_counts.items()):
        volumes = sorted((v, n) for (g, v), n in by_grade_volume.items()
                         if g == grade)
        detail = ", ".join(f"tập {v}: {n} Unit" for v, n in volumes)
        lines.append(f"- **Lớp {grade}: {total} Unit** ({detail}).")
    lines.append(
        f"Đã đối chiếu **{len(by_grade_volume)} tập PDF** "
        f"với {len(included)} tiêu đề Unit riêng biệt. "
        "Các Unit trùng số ở lớp/tập khác nhau được tính riêng."
    )
    if request.declared_books is not None and is_all:
        lines.append(
            f"**Lưu ý:** Bạn gọi là '{request.declared_books} cuốn sách'; "
            f"hệ thống hiểu là {len(available_grades)} khối lớp. "
            f"Kho thực tế có {len(by_grade_volume)} tập PDF."
        )
    evidence_rows = []
    for (grade, volume), units in sorted(books.items()):
        first = units[0]
        evidence_rows.append({
            "kind": "verified_unit_count", "grade": str(grade),
            "volume": str(volume), "count": str(len(units)),
            "unit_count": str(len(units)),
            "graph": first["graph"], "block": first["block"],
            "page": first["page"], "source_type": "verified_source_pdf_unit_header",
            "unit_sources": [{
                "unit": u["unit_number"], "page": u["page"],
                "block": u["block"], "graph": u["graph"],
            } for u in units],
            "label": f"Lớp {grade}, tập {volume}: {len(units)} Unit",
            "display_label": f"Lớp {grade}, tập {volume}: {len(units)} Unit",
        })
    if service.context is not None:
        service.context.unit_count_last = True
        # Corpus-wide counting is a scope reset. Forget the prior selected
        # book so the next explicit 'cả 5 lớp' cannot inherit grade 3.
        service.context.grade = (
            next(iter(selected_grades)) if len(selected_grades) == 1 else None)
        service.context.volume = (
            next(iter(selected_volumes))
            if selected_volumes is not None and len(selected_volumes) == 1
            else None)
        service.context.unit = None
        service.context.lesson = None
        service.context.book_mentions = []
    return result("\n".join(lines), rows=evidence_rows,
                  graphs=sorted({r["graph"] for r in included}),
                  query=listing.sparql_query)
