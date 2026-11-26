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


def parse_multigrade_unit_titles(question: str) -> MultiGradeUnitTitleRequest | None:
    """Disambiguate 'Unit 7 của 12 lớp' from 'Unit 7 lớp 12'."""
    normalized = fold(question or "")
    if not normalized or len(normalized) > 500:
        return None
    unit_matches = list(_UNIT_NUMBER.finditer(normalized))
    if len(unit_matches) != 1:
        return None
    unit_match = unit_matches[0]
    unit_number = int(unit_match.group(1))
    if not 1 <= unit_number <= 20:
        return None
    # A printed title may itself contain "name"/"title"; those English
    # tokens are NOT evidence that the user requests a multi-grade title list.
    # Single-Unit learning-content questions take precedence unless an actual
    # plural/ranged group of grades is explicitly requested.
    from .source_unit_title_v3 import parse_unit_title_request
    single_unit_topic = parse_unit_title_request(question)
    group_scopes = [
        m for m in _GROUP_COUNT.finditer(normalized)
        if not (unit_match.start() <= m.start() < unit_match.end())
    ]
    explicitly_multi = (
        bool(_ALL.search(normalized) or _GRADE_SPAN.search(normalized)
             or group_scopes)
        or len(set(_GRADE.findall(normalized))) > 1
    )
    if (single_unit_topic is not None
            and single_unit_topic.topic_question
            and single_unit_topic.unit_number == unit_number
            and not explicitly_multi):
        return None
    # A listing verb is not a request for Unit *titles* by itself:
    # 'List the vocabulary in Unit 1 Grade 6' must stay vocabulary QA.
    # A cross-grade Unit-number listing may omit 'names', but only when
    # its grade scope is explicitly plural/ranged and the requested item
    # is not vocabulary/grammar/page/examples or other lesson content.
    if _BAD_ORDINAL.search(normalized) or _NON_TITLE_SUBJECT.search(normalized):
        return None
    has_title_word = bool(_TITLE_INTENT.search(normalized))
    has_list_scope = bool(_LIST_REQUEST.search(normalized) and (
        _ALL.search(normalized) or _GRADE_SPAN.search(normalized)
        or _GROUP_COUNT.search(normalized)
        or len(set(_GRADE.findall(normalized))) > 1
    ))
    if not has_title_word and not has_list_scope:
        return None

    # 'Unit 7 lớp 12' is an ordinal followed by a grade selector.
    # Regex '7 lớp' overlaps the Unit ordinal and is NOT 'seven grades'.
    group = next((m for m in _GROUP_COUNT.finditer(normalized)
                  if not (unit_match.start() <= m.start() < unit_match.end())
                  and not re.search(
                      r"\b(?:lop|khoi|grade|class)\s*$", normalized[:m.start()])),
                 None)
    # fold() removes punctuation, including '-' in 'lớp 3 - lớp 6'.
    # Keep punctuation only for scope-range recognition.
    with_punctuation = unicodedata.normalize("NFKD", str(question).casefold())
    with_punctuation = "".join(
        ch for ch in with_punctuation.replace("đ", "d")
        if not unicodedata.combining(ch)
    )
    grade_range = (_GRADE_SPAN.search(with_punctuation)
                   or _GRADE_SPAN.search(normalized))
    explicitly_all = bool(_ALL.search(normalized))
    volume_match = _VOLUME.search(normalized)
    volume = int(volume_match.group(1)) if volume_match else None
    if grade_range is not None:
        first, last = map(int, grade_range.groups())
        if first >= last:
            return None
        return MultiGradeUnitTitleRequest(
            unit_number, grades=tuple(range(first, last + 1)), volume=volume)
    if group:
        # "12 lớp" counts the groups; don't turn 12 into grade 12.
        return MultiGradeUnitTitleRequest(
            unit_number, declared_groups=int(group.group(1)),
            all_grades=True, volume=volume)

    explicit_grades = tuple(dict.fromkeys(map(int, _GRADE.findall(normalized))))
    # An explicit list of two or more grades beats the vague 'các lớp'.
    # Do not widen 'các lớp 3 và lớp 4' to the whole corpus.
    if len(explicit_grades) > 1:
        return MultiGradeUnitTitleRequest(
            unit_number, grades=explicit_grades, volume=volume)
    if explicitly_all:
        return MultiGradeUnitTitleRequest(unit_number, all_grades=True, volume=volume)
    if explicit_grades:
        return MultiGradeUnitTitleRequest(
            unit_number, grades=explicit_grades, volume=volume)
    # A title without an explicit grade is ambiguous: ask instead of
    # hallucinating one answer or falsely reporting the Unit is absent.
    return MultiGradeUnitTitleRequest(unit_number, volume=volume)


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

    if request.declared_groups is not None:
        if request.declared_groups != 12:
            # 5 grades is ambiguous without naming *which* 5.
            return result(
                f"Bạn yêu cầu tên Unit {request.unit_number} của "
                f"{request.declared_groups} lớp nhưng chưa xác định là "
                "những lớp nào. Hãy ghi rõ phạm vi, ví dụ lớp 1 đến lớp 5.",
                error="ambiguous_grade_group_scope",
            )
        selected = tuple(range(1, 13))
    elif request.grades:
        selected = request.grades
    elif request.all_grades:
        selected = tuple(available)
    else:
        return result(
            f"Unit {request.unit_number} có tên khác nhau ở từng lớp. "
            "Bạn muốn xem lớp nào? Ví dụ: “Tên Unit 7 lớp 3” "
            "hoặc “Tên Unit 7 của 12 lớp”.",
            error="missing_multigrade_scope",
        )

    if not selected:
        return result("Chưa có nguồn sách nào được công bố trong KB.",
                      error="source_scope_not_found")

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
        if unit_no != request.unit_number or grade not in selected_set:
            continue
        if not (graph in idx.dataset_graphs and block and page > 0):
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
        int(r["grade"]), int(r["volume"])))
    found_grades = {int(row["grade"]) for row in found}
    missing = sorted(selected_set - found_grades)
    if not found:
        return result(
            f"Chưa xác minh được Unit {request.unit_number} trong "
            f"các lớp {', '.join(map(str, selected))}. "
            "Cần kiểm tra SourceBlock/graph nguồn, không tự tạo tên bài.",
            error="source_unit_titles_not_verified",
            sparql=catalogue.sparql_query,
        )
    heading = (
        f"**Tên Unit {request.unit_number} của lớp {selected[0]} "
        "trong sách Global Success:**"
        if len(selected) == 1 else
        f"**Tên Unit {request.unit_number} trong {len(found_grades)} "
        "lớp Global Success có nguồn PDF:**"
    )
    lines = [heading]
    for row in found:
        title = row["unit_title"] or "(chưa xác minh được tiêu đề)"
        lines.append(
            f"- **Lớp {row['grade']} – Tập {row['volume']}:** "
            f"Unit {request.unit_number} – {title} "
            f"(trang PDF {row['page']})."
        )
    if missing:
        lines.append(
            "**Chưa xác minh nguồn ở lớp:** " + ", ".join(map(str, missing))
            + ". Không suy đoán tiêu đề còn thiếu."
        )
    if any(
        len(part) >= 22 and part.isupper()
        for row in found for part in row["unit_title"].split()
    ):
        lines.append(
            "Lưu ý: một số tên bài viết hoa liền chữ do OCR; đây là "
            "nguyên văn từ danh mục nguồn, cần đối chiếu lại PDF."
        )
    return result("\n".join(lines), found, sparql=catalogue.sparql_query)
