"""Source-grounded groups of Unit titles duplicated across grade levels.

"2 nhóm" means two *different normalized Unit-title groups*, each including
at least two verified grades; not two Unit rows or two requested grades.
No hardcoded titles, grade mappings, or generated SPARQL.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import re

from .entity_linker import EntityLinkingResult
from .intent_classifier import IntentDecision
from .semantic_facets_v3 import fold
from .service import QAResult
from .source_unit_reverse_title_v3 import _compact
from .source_unit_keyword_v3 import _SOURCE, _BLOCK


_UNIT = re.compile(r"\b(?:units?|bai\s+hoc|lesson(?:s)?)\b")
_DUPLICATE = re.compile(
    r"\b(?:ten\s+giong(?:\s+nhau)?|giong\s+(?:nhau|ten)|"
    r"ten\s+trung(?:\s+nhau)?|trung\s+ten|trung\s+nhau|"
    r"cung\s+ten|ten\s+(?:tuong\s+tu|giong\s+het)|"
    r"same\s+(?:title|name|names|titles)|"
    r"identical\s+(?:title|name|names|titles)|"
    r"duplicate(?:d)?\s+(?:unit\s+)?(?:title|name|titles|names))\b"
)
_GROUP = re.compile(r"\b(\d{1,2})\s*(?:nhom|groups?)\b")
_GROUP_WORD = re.compile(
    r"\b(mot|hai|ba|bon|tu|nam|sau|bay|tam|chin|muoi)\s*"
    r"(?:nhom|groups?)\b"
)
_WORD_TO_NUMBER = {
    "mot": 1, "hai": 2, "ba": 3, "bon": 4, "tu": 4,
    "nam": 5, "sau": 6, "bay": 7, "tam": 8, "chin": 9, "muoi": 10,
}
_GRADE = re.compile(r"\b(?:lop|khoi|grade|class)\s*(1[0-2]|[1-9])\b")
_GRADE_RANGE = re.compile(
    r"\b(?:lop|grade|class)\s*(1[0-2]|[1-9])\s*"
    r"(?:den|toi|to|through|[-–])\s*"
    r"(?:(?:lop|grade|class)\s*)?(1[0-2]|[1-9])\b"
)
_GRADE_GROUP_COUNT = re.compile(
    r"\b(1[0-2]|[1-9])\s*(?:lop|khoi|grades?|classes)\b"
)
_VOLUME = re.compile(r"\b(?:tap|quyen|volume|vol|book)\s*([12])\b")
_ALL = re.compile(
    r"\b(?:tat\s+ca|toan\s+bo|moi\s+lop|cac\s+lop|"
    r"all\s+grades|all\s+groups|every\s+grade)\b"
)
_OTHER_TARGET = re.compile(
    r"\b(?:tu\s+vung|vocabulary|words?|ngu\s+phap|grammar|"
    r"ipa|phat\s+am|trang|pages?|cau\s+vi\s+du|example\s+sentence)\b"
)


@dataclass(frozen=True)
class DuplicateUnitGroupRequest:
    limit: int | None = None
    grades: tuple[int, ...] = ()
    declared_grade_groups: int | None = None
    volume: int | None = None


def parse_duplicate_unit_groups(question: str) -> DuplicateUnitGroupRequest | None:
    text = fold(question or "")
    if not 10 <= len(text) <= 500:
        return None
    if not _UNIT.search(text) or not _DUPLICATE.search(text):
        return None
    if _OTHER_TARGET.search(text):
        return None
    match = _GROUP.search(text)
    if match:
        limit = int(match.group(1))
    else:
        named = _GROUP_WORD.search(text)
        limit = _WORD_TO_NUMBER[named.group(1)] if named else None
    if limit is not None and not 1 <= limit <= 50:
        return None

    # Distinguish "12 lớp" (cardinality of grades) from "lớp 12".
    grade_group_match = _GRADE_GROUP_COUNT.search(text)
    declared = int(grade_group_match.group(1)) if grade_group_match else None
    span = _GRADE_RANGE.search(text)
    if span is None:
        # fold() strips punctuation so inspect the raw Unicode-normalized
        # version as well for 'lớp 1 - lớp 5'.
        import unicodedata
        original = unicodedata.normalize("NFKD", question.casefold())
        original = "".join(
            c for c in original.replace("đ", "d")
            if not unicodedata.combining(c)
        )
        span = _GRADE_RANGE.search(original)
    if span:
        first, last = map(int, span.groups())
        if first > last:
            return None
        grades = tuple(range(first, last + 1))
    elif declared:
        grades = ()  # number of grade groups, NEVER a grade number
    else:
        grades = tuple(dict.fromkeys(map(int, _GRADE.findall(text))))
    volume = _VOLUME.search(text)
    return DuplicateUnitGroupRequest(
        limit=limit, grades=grades, declared_grade_groups=declared,
        volume=int(volume.group(1)) if volume else None,
    )


def verified_duplicate_groups(rows: list[dict], index, *,
                              grades: tuple[int, ...] = (),
                              volume: int | None = None) -> list[list[dict]]:
    """Pure matching over validated Unit headings; only cross-grade duplicates."""
    groups: dict[str, list[dict]] = defaultdict(list)
    accepted = set()
    for item in rows:
        try:
            grade, book_volume, unit, page = (
                int(item[k]) for k in ("grade", "volume", "unit_number", "page")
            )
            title = str(item["unit_title"]).strip()
            graph, block = str(item["graph"]), str(item["block"])
        except (KeyError, ValueError, TypeError):
            continue
        if not title or not 1 <= grade <= 12 or not 1 <= book_volume <= 2:
            continue
        if unit < 1 or page < 1 or not _SOURCE.fullmatch(graph):
            continue
        if graph not in index.dataset_graphs or not _BLOCK.fullmatch(block):
            continue
        books = index.dataset_books.get(graph, [])
        if len(books) != 1 or books[0].grade != grade or books[0].volume != book_volume:
            continue
        if (grades and grade not in grades) or (
                volume is not None and book_volume != volume):
            continue
        key = _compact(title)
        if len(key) < 2:
            continue
        identity = (graph, unit)
        if identity in accepted:
            continue
        accepted.add(identity)
        groups[key].append({
            "kind": "source_unit_duplicate_title",
            "unit_title": title, "unit": f"Unit {unit}",
            "unit_number": str(unit), "grade": str(grade),
            "volume": str(book_volume), "page": str(page),
            "block": block, "graph": graph,
            "source_type": "source_pdf_unit_header",
            "label": f"Unit {unit} – {title}",
        })
    qualified = [
        sorted(members, key=lambda r: (int(r["grade"]), int(r["volume"]),
                                      int(r["unit_number"])))
        for members in groups.values()
        if len({int(r["grade"]) for r in members}) >= 2
    ]
    # Most cross-grade recurrence first; ties alphabetical by normalized
    # title for stable, reproducible results; never fixed example names.
    qualified.sort(key=lambda members: (
        -len({int(r["grade"]) for r in members}),
        _compact(members[0]["unit_title"]),
    ))
    return qualified


def answer_duplicate_unit_groups(service, question: str,
                                 request: DuplicateUnitGroupRequest) -> QAResult:
    from .source_unit_catalogue_v3 import answer_source_unit_catalogue

    intent = IntentDecision(
        "LIST_DUPLICATE_UNIT_TITLES", .99,
        "group_source_verified_unit_headings_across_grades",
        action="list", content_type="unit",
    )
    entities = EntityLinkingResult()
    entities.all_requested = True

    def result(rows, message, *, error=None, query=None):
        return QAResult(
            question=question, intent=intent, entities=entities, planned=None,
            sparql_query=query, rows=rows, answer_text=message, error=error,
            graphs=sorted({r["graph"] for r in rows}), context=service.context,
        )

    index = service._graph_index()
    available = {book.grade for graph in index.dataset_graphs
                 for book in index.dataset_books.get(graph, [])}
    if (request.declared_grade_groups is not None
            and request.declared_grade_groups != len(available)
            and not request.grades):
        return result(
            [], f"Kho dữ liệu hiện xác minh được {len(available)} lớp. "
            f"Bạn đang yêu cầu {request.declared_grade_groups} lớp nhưng "
            "chưa nêu đó là những lớp nào. Hãy cung cấp phạm vi lớp.",
            error="ambiguous_duplicate_unit_grade_scope",
        )
    if request.grades and not set(request.grades).issubset(available):
        return result([], "Có lớp được yêu cầu chưa có PDF được xác minh.",
                      error="missing_grade_source")
    # Fetch ALL source-backed Unit headings. It is crucial that this query
    # does not cut the catalogue to the requested group count.
    scope = EntityLinkingResult()
    scope.all_requested = True
    cat = answer_source_unit_catalogue(
        service, "Liệt kê tất cả các Unit có nguồn PDF",
        entities=scope,
        intent=IntentDecision("LIST_UNITS", .99, "duplicate_group_catalogue"),
    )
    if cat.error is not None:
        return result([], "Không thể đối chiếu danh mục Unit từ Fuseki: "
                      + cat.answer_text, error=cat.error, query=cat.sparql_query)

    groups = verified_duplicate_groups(
        cat.rows, index, grades=request.grades, volume=request.volume,
    )
    selected = groups[:request.limit] if request.limit else groups
    if not selected:
        return result(
            [], "Chưa tìm thấy nhóm tên Unit trùng nhau ở ít nhất hai "
            "lớp trong phạm vi sách đã xác minh.",
            error="no_duplicate_unit_title_groups", query=cat.sparql_query,
        )

    n = len(groups)
    shown = len(selected)
    lines = [
        f"Tìm thấy {n} nhóm tên Unit giống nhau ở ít nhất hai lớp "
        "trong sách Global Success."
    ]
    if request.limit is not None:
        lines.append(
            f"Hiển thị {shown} nhóm theo yêu cầu "
            f"(ưu tiên số lớp trùng nhiều nhất; sau đó theo tên)."
        )
    flat: list[dict] = []
    for group_id, members in enumerate(selected, 1):
        title = members[0]["unit_title"]
        lines.append(
            f"**Nhóm {group_id} — {title}** "
            f"({len(members)} Unit, {len(set(r['grade'] for r in members))} lớp):"
        )
        for member in members:
            row = dict(member)
            row["group_number"] = str(group_id)
            row["group_title"] = title
            row["group_size"] = str(len(members))
            flat.append(row)
            lines.append(
                f"- Lớp {row['grade']}, tập {row['volume']}, "
                f"Unit {row['unit_number']} — “{row['unit_title']}”, "
                f"trang PDF {row['page']}."
            )
    lines.append(
        "Tiêu chí: so sánh đầy đủ tên Unit sau khi bỏ khác biệt "
        "hoa/thường, khoảng trắng và dấu câu do OCR; "
        "không gộp các bài chỉ giống chủ đề hoặc từ khóa. "
        "Mỗi Unit có graph và SourceBlock riêng."
    )
    return result(flat, "\n".join(lines), query=cat.sparql_query)
