"""Source-grounded Unit N title lookup for one or multiple grades.

A number after "Unit" denotes an ordinal. A number before "lớp" denotes
a count of grade groups (e.g. 12 lớp), NOT Grade 12. This narrowly scoped
route runs before the generic single-Unit / book-info question handlers.

The actual titles, page numbers and blocks come only from the existing
verified Fuseki source catalogue; none are stored as answer templates.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata

from .entity_linker import EntityLinkingResult
from .intent_classifier import IntentDecision
from .semantic_facets_v3 import fold
from .service import QAResult

_UNIT_NUMBER = re.compile(r"\b(?:unit|bai\s+hoc)\s*(\d{1,2})\b")
_TITLE_INTENT = re.compile(
    r"\b(?:ten|tua\s+de|tieu\s+de|ten\s+goi|"
    r"titles?|names?|named|called)\b"
)
_LIST_REQUEST = re.compile(r"\b(?:liet\s+ke|danh\s+sach|list)\b")
_NON_TITLE_SUBJECT = re.compile(
    r"\b(?:vocabulary|tu\s+vung|words?|tu\s+nao|"
    r"grammar|ngu\s+phap|ipa|phat\s+am|pronunciation|"
    r"meaning|nghia|examples?|vi\s+du|sentences?|cau|"
    r"exercise|exercises|bai\s+tap|page|trang|"
    r"content|noi\s+dung|topics?|themes?|chu\s+de)\b"
)
_GRADE_SPAN = re.compile(
    r"\b(?:lop|khoi|grade|class)\s*(1[0-2]|[1-9])\s*"
    r"(?:den|toi|to|through|[-–])\s*"
    r"(?:(?:lop|khoi|grade|class)\s*)?(1[0-2]|[1-9])\b"
)
_GRADE = re.compile(r"\b(?:lop|khoi|grade|class)\s*(1[0-2]|[1-9])\b")
_VOLUME = re.compile(r"\b(?:tap|quyen|volume|vol|book)\s*([12])\b")
_GROUP_COUNT = re.compile(r"\b(\d{1,2})\s*(?:lop|khoi|grades?|classes?)\b")
_ALL = re.compile(
    r"\b(?:tat\s+ca(?:\s+cac)?\s+lop|"
    r"moi\s+lop|cac\s+lop|"
    r"all\s+(?:(?:12|the)\s+)?grades?|"
    r"every\s+grade|each\s+grade|across\s+(?:all\s+)?grades?)\b"
)
_BAD_ORDINAL = re.compile(
    r"\b(?:bao\s+nhieu|how\s+many|dem|count)\b"
)


@dataclass(frozen=True)
class MultiGradeUnitTitleRequest:
    unit_number: int
    grades: tuple[int, ...] = ()
    declared_groups: int | None = None
    all_grades: bool = False
    volume: int | None = None
    unit_numbers: tuple[int, ...] = ()
    scope_error: str | None = None

    @property
    def ordinals(self):
        return self.unit_numbers or (self.unit_number,)


def _number_scope(text, noun, maximum):
    """Extract lists/ranges following a typed noun, not unrelated numerals."""
    pattern = re.compile(
        rf"\b(?:{noun})\s*(\d{{1,3}}(?:\s*(?:,|;|va\b|and\b|&|den\b|toi\b|to\b|through\b|[-–])\s*(?:(?:{noun})\s*)?\d{{1,3}})*)\b"
    )
    values, spans, invalid = [], [], False
    for m in pattern.finditer(text):
        spans.append(m.span())
        nums = list(re.finditer(r"\d+", m.group(1)))
        previous = None
        for n in nums:
            value = int(n.group())
            if not 1 <= value <= maximum:
                invalid = True
            if previous is not None:
                sep = m.group(1)[previous.end():n.start()]
                if re.search(r"[-–]|\b(?:den|toi|to|through)\b", sep):
                    lo = int(previous.group())
                    if not 1 <= lo <= value <= maximum:
                        invalid = True
                    else:
                        values.extend(range(lo, value + 1))
            values.append(value)
            previous = n
    return tuple(dict.fromkeys(values)), spans, invalid


def parse_multigrade_unit_titles(question: str) -> MultiGradeUnitTitleRequest | None:
    """Resolve explicit set scope independently of listing/title verbs."""
    normalized = fold(question or "")
    if not normalized or len(normalized) > 500:
        return None
    if (_BAD_ORDINAL.search(normalized) or _NON_TITLE_SUBJECT.search(normalized)
            or re.search(r"\b(?:compare|so sanh|translate|dich|khac nhau|giong nhau)\b", normalized)):
        return None
    raw = unicodedata.normalize("NFKD", str(question).casefold().replace("đ","d"))
    raw = "".join(ch for ch in raw if not unicodedata.combining(ch))
    # Quoted text may be a specific title, not a numeric scope.
    if re.search(r'["“”]', raw):
        return None
    units, unit_spans, bad_unit = _number_scope(raw, r"units?|bai\s+hoc", 30)
    if not units:
        return None
    grades, grade_spans, bad_grade = _number_scope(raw, r"lop|khoi|grades?|class(?:es)?", 12)
    volumes, volume_spans, bad_volume = _number_scope(raw, r"tap|quyen|volume|vol\.?", 2)
    group = next((m for m in _GROUP_COUNT.finditer(raw)
                  if not any(a <= m.start() < b for a,b in unit_spans+grade_spans+volume_spans)), None)
    explicitly_all = bool(_ALL.search(normalized) or re.search(
        r"\b(?:all|every|each)\s+(?:the\s+)?classes\b|\b(?:tat ca|toan bo)\s+(?:chuong trinh|12 lop)\b",
        normalized))
    multi = explicitly_all or group is not None or len(grades)>1 or len(units)>1
    has_title = bool(_TITLE_INTENT.search(normalized))
    if not multi:
        from .source_unit_title_v3 import parse_unit_title_request
        single = parse_unit_title_request(question)
        if single is not None or not has_title:
            return None
    error = None
    if bad_unit or bad_grade or bad_volume or len(volumes)>1:
        error = "invalid_unit_set_scope"
    elif group is not None and grades and int(group.group(1)) != len(grades):
        error = "conflicting_grade_group_scope"
    return MultiGradeUnitTitleRequest(
        units[0], grades=grades, declared_groups=int(group.group(1)) if group else None,
        all_grades=explicitly_all or group is not None,
        volume=volumes[0] if len(volumes)==1 else None, unit_numbers=units, scope_error=error)


def resolve_unit_set_grades(request):
    from src.ingestion.grade_collections import ALL_VOLUMES
    if request.scope_error:
        return (), request.scope_error
    if request.grades:
        return tuple(sorted(set(request.grades))), None
    if request.declared_groups is not None and request.declared_groups != len(ALL_VOLUMES):
        return (), "ambiguous_grade_group_scope"
    if request.all_grades:
        return tuple(sorted(ALL_VOLUMES)), None
    return (), "missing_multigrade_scope"


def format_unit_set(rows, request, grades, *, incomplete=False):
    ordinals=", ".join(map(str,request.ordinals))
    lines=[f"**Danh sách Unit {ordinals} theo lớp và tập sách Global Success**",
           f"Tìm thấy {len(rows)} bài thuộc {len({int(r['grade']) for r in rows})}/{len(grades)} lớp được yêu cầu."]
    for row in sorted(rows,key=lambda r:(int(r["grade"]),int(r["volume"]),int(r["unit_number"]))):
        lines.append(f"- **Lớp {row['grade']} – Tập {row['volume']}:** Unit {row['unit_number']} – {row['unit_title']} (trang PDF {row['page']}).")
    missing=[(g,u) for g in grades for u in request.ordinals
             if not any(int(r["grade"])==g and int(r["unit_number"])==u for r in rows)]
    if missing:
        lines.append("**Chưa tìm thấy hoặc chưa xác minh trong phạm vi nguồn:** "+
                     "; ".join(f"lớp {g}, Unit {u}" for g,u in missing)+".")
    if incomplete:
        lines.append("Một số nguồn sách chưa xác minh được; không khẳng định danh sách đầy đủ.")
    lines.append("Tên bài theo nguồn sách; những tiêu đề bị dính chữ do OCR có thể cần đối chiếu PDF.")
    return "\n".join(lines)


def answer_multigrade_unit_titles(service, question: str,
                                  request: MultiGradeUnitTitleRequest) -> QAResult:
    """List each verified source Unit across chosen grade groups only."""
    from .source_unit_catalogue_v3 import answer_source_unit_catalogue

    idx = service._graph_index()
    available = sorted({
        book.grade
        for graph in idx.dataset_graphs
        for book in idx.dataset_books.get(graph, [])
    })
    intent = IntentDecision(
        "LIST_UNITS", .99, "multi_grade_one_unit_title_source_catalogue",
        action="list", content_type="unit",
    )
    entities = EntityLinkingResult()
    entities.all_requested = True

    def result(text: str, rows=None, *, error=None, sparql=None):
        evidence = rows or []
        return QAResult(
            question=question, intent=intent, entities=entities,
            planned=None, sparql_query=sparql, rows=evidence,
            answer_text=text, error=error,
            graphs=sorted({r["graph"] for r in evidence}),
            context=service.context,
        )

    selected, scope_error = resolve_unit_set_grades(request)
    if scope_error:
        return result("Chưa xác định được phạm vi lớp/tập/Unit hợp lệ. Hãy nêu rõ lớp, khoảng lớp hoặc toàn bộ chương trình.", error=scope_error)

    # The source catalogue itself validates PDF heading, graph and block
    # before presenting a title. Do not substitute local JSON on error.
    catalogue = answer_source_unit_catalogue(
        service, "liệt kê tất cả các Unit",
        entities=entities, intent=intent,
    )
    if catalogue.error:
        return result(
            "Chưa thể xác minh tiêu đề Unit từ RDF/Fuseki: "
            + catalogue.answer_text,
            error=catalogue.error,
        )

    selected_set = set(selected)
    ordered = {}
    for row in catalogue.rows:
        try:
            unit_no = int(row.get("unit_number", 0))
            grade = int(row.get("grade", 0))
            page = int(row.get("page", 0))
            graph = str(row.get("graph", ""))
            block = str(row.get("block", ""))
            title = str(row.get("unit_title", "")).strip()
        except (TypeError, ValueError):
            continue
        if unit_no not in request.ordinals or grade not in selected_set:
            continue
        if not (graph in idx.dataset_graphs and block and page > 0 and title):
            continue
        books = idx.dataset_books.get(graph, [])
        if (len(books) != 1 or books[0].grade != grade
                or (request.volume is not None
                    and books[0].volume != request.volume)):
            continue
        key = (grade, books[0].volume, unit_no)
        ordered.setdefault(key, {
            "kind": "verified_source_unit_title",
            "unit": str(unit_no),
            "unit_number": str(unit_no),
            "unit_title": title,
            "label": f"Unit {unit_no} – {title}" if title else f"Unit {unit_no}",
            "grade": str(grade), "volume": str(books[0].volume),
            "graph": graph, "block": block, "page": str(page),
            "source_type": "source_pdf_unit_header",
        })

    found = sorted(ordered.values(), key=lambda r: (
        int(r["grade"]), int(r["volume"]), int(r["unit_number"])))
    if not found:
        return result("Chưa xác minh được Unit trong phạm vi nguồn đã chọn.",
                      error="source_unit_titles_not_verified",sparql=catalogue.sparql_query)
    from src.ingestion.grade_collections import ALL_VOLUMES
    expected_slots={(g,v) for g in selected for v in ALL_VOLUMES.get(g,())
                    if request.volume is None or v==request.volume}
    available_slots={(book.grade,book.volume) for graph in idx.dataset_graphs
                     for book in idx.dataset_books.get(graph,[])}
    return result(format_unit_set(found,request,selected,
                                  incomplete=not expected_slots.issubset(available_slots)),
                  found,sparql=catalogue.sparql_query)
