"""Answer synthesis for the QA layer — PHASE 20.

Why this module exists
----------------------
The old answer builder read a single ``label`` cell per row and joined
them with commas.  That produced "Unit 10: At the zoo, Break time
activities, ..." for a question that asked for the *content* of a page:
the row shape of a Unit list was mistaken for the answer.

A useful answer needs three things the old builder never had:

* the **kind** of every row (block / vocabulary / activity / lesson …),
  so the answer can be grouped the way a teacher would group it;
* the **provenance** of every row (page, source PDF, block), so the
  answer can be traced back to the book;
* an honest statement of what is **missing** — a page with no published
  ``ex:Activity`` must say so instead of implying there is none.

Everything here works on the rows that the SPARQL templates return; no
new data is invented and no row is dropped silently.
"""

from __future__ import annotations

__version__ = "1.1.0"

from dataclasses import dataclass, field
from typing import Any

#: The entity classes the content templates may return, mapped to the
#: label a teacher would use.  Every class exists in
#: ``ontology/education.ttl``.
_KIND_LABELS: dict[str, str] = {
    "VocabularyItem": "Từ vựng",
    "SentencePattern": "Mẫu câu / câu thoại",
    "Activity": "Hoạt động",
    "Exercise": "Bài tập",
    "Dialogue": "Hội thoại",
    "Track": "Track",
    "Lesson": "Bài học (Lesson)",
    "Unit": "Unit",
    "Section": "Mục (Section)",
    "Review": "Ôn tập (Review)",
    "GrammarPoint": "Ngữ pháp",
    "SourceBlock": "Nội dung trang",
    "Topic": "Chủ đề",
    "Question": "Câu hỏi",
    "Instruction": "Hướng dẫn",
}

#: The order the kinds are presented in — the order a lesson is taught.
_KIND_ORDER: list[str] = [
    "Lesson",
    "Activity",
    "Dialogue",
    "Exercise",
    "VocabularyItem",
    "SentencePattern",
    "Track",
    "Review",
    "Section",
    "GrammarPoint",
    "SourceBlock",
]

#: Short Vietnamese labels for the content-type filters.
_CONTENT_LABELS: dict[str, str] = {
    "vocabulary": "từ vựng",
    "dialogue": "hội thoại",
    "activity": "hoạt động",
    "exercise": "bài tập",
    "track": "track",
    "review": "ôn tập",
    "grammar": "ngữ pháp",
    "sentence": "mẫu câu",
    "topic": "chủ đề",
    "lesson": "bài học",
}


def _short(uri: str) -> str:
    """Human-readable tail of a URI."""
    if not uri:
        return ""
    if "://" in uri:
        tail = uri.rsplit("/", 1)[-1]
        return tail.split("#")[-1]
    return uri.rsplit(":", 1)[-1]


def _kind_of(row: dict[str, str]) -> str:
    """The entity class of a row, read from its ``kind`` cell."""
    kind = (row.get("kind") or "").strip()
    if not kind:
        return ""
    return kind.rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def _label_of(row: dict[str, str]) -> str:
    """The human label of a row."""
    for key in ("label", "text", "unitTitle"):
        value = (row.get(key) or "").strip()
        if value:
            return value
    return ""


def _page_of(row: dict[str, str]) -> str:
    """The page number of a row, as a string."""
    value = (row.get("pageNum") or row.get("page") or "").strip()
    return value


@dataclass
class AnswerSection:
    """One group of the answer (one kind of content)."""

    kind: str
    title: str
    items: list[str] = field(default_factory=list)
    pages: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return _KIND_LABELS.get(self.kind, self.kind)


def _pdf_of(row: dict[str, str]) -> str:
    """The source PDF of a row."""
    return (row.get("pdf") or "").strip()


def _owner_unit_label(
    rows: list[dict[str, str]],
    *,
    unit_title: str = "",
    unit_number: int | None = None,
) -> str:
    """The Unit that **owns** the page, as the graph says ("Unit 10 — Break time activities").

    The rows carry ``unitNum`` / ``unitTitle`` of the Unit the retrieved
    rows belong to — that is the evidence.  ``unit_title`` is the
    catalogue title of the Unit the *question* names; it is only used
    when that Unit is the one that owns the page, otherwise the answer
    would attribute the page to a Unit that does not own it.
    """
    numbers: list[str] = []
    titles: dict[str, str] = {}
    for row in rows:
        num = (row.get("unitNum") or "").strip()
        title = (row.get("unitTitle") or "").strip()
        if num and num not in numbers:
            numbers.append(num)
        if num and title and title != f"Unit {num}":
            titles.setdefault(num, title)

    if unit_number is not None and str(unit_number) in numbers:
        owner_num = str(unit_number)
    elif numbers:
        owner_num = numbers[0]
    else:
        # No owner in the evidence — only the catalogue title is known.
        return (unit_title or "").strip()

    title = ""
    if unit_number is not None and owner_num == str(unit_number):
        title = (unit_title or "").strip()
    if not title:
        title = titles.get(owner_num, "")

    label = f"Unit {owner_num}"
    if title:
        label += f" — {title}"
    return label


def _group(rows: list[dict[str, str]]) -> list[AnswerSection]:
    """Group the rows by their entity kind, in teaching order."""
    buckets: dict[str, AnswerSection] = {}
    for row in rows:
        kind = _kind_of(row) or "SourceBlock"
        label = _label_of(row)
        if not label:
            continue
        section = buckets.get(kind)
        if section is None:
            section = AnswerSection(
                kind=kind,
                title=_KIND_LABELS.get(kind, kind),
                items=[],
                pages=[],
            )
            buckets[kind] = section
        if label not in section.items:
            section.items.append(label)
        page = _page_of(row)
        if page and page not in section.pages:
            section.pages.append(page)

    ordered: list[AnswerSection] = []
    for kind in _KIND_ORDER:
        section = buckets.pop(kind, None)
        if section is not None:
            ordered.append(section)
    for kind in sorted(buckets):
        ordered.append(buckets[kind])
    return ordered


def _distinct_pdfs(rows: list[dict[str, str]]) -> list[str]:
    """The source PDFs the rows come from, in first-seen order."""
    out: list[str] = []
    for row in rows:
        pdf = _pdf_of(row)
        if pdf and pdf not in out:
            out.append(pdf)
    return out


def _provenance_line(rows: list[dict[str, str]]) -> str:
    """The provenance footer: where the answer came from."""
    pages: list[str] = []
    pdfs: list[str] = []
    blocks = 0
    for row in rows:
        page = _page_of(row)
        if page and page not in pages:
            pages.append(page)
        pdf = (row.get("pdf") or "").strip()
        if pdf and pdf not in pdfs:
            pdfs.append(pdf)
        if row.get("block"):
            blocks += 1
    parts: list[str] = []
    if pages:
        parts.append("trang " + ", ".join(pages[:12]))
    if pdfs:
        parts.append("nguồn: " + ", ".join(pdfs[:3]))
    if blocks:
        parts.append(f"{blocks} khối văn bản")
    if not parts:
        return ""
    return "Nguồn: " + "; ".join(parts) + "."


def _missing_note(rows: list[dict[str, str]], wanted: list[str]) -> str:
    """What the KB does **not** have for this question."""
    if rows:
        return ""
    wanted_labels = ", ".join(
        _CONTENT_LABELS.get(w, w) for w in wanted if w
    )
    if wanted_labels:
        return (
            f"KB chưa có dữ liệu {wanted_labels} cho phạm vi này. "
            "Có thể trang đó chưa được nạp, hoặc dữ liệu nằm ở tập sách khác."
        )
    return "KB chưa có dữ liệu cho phạm vi này."


def build_page_answer(
    rows: list[dict[str, str]],
    *,
    page: int | None = None,
    wanted: list[str] | None = None,
    title: str = "",
    unit_title: str = "",
    unit_number: int | None = None,
) -> str:
    """Answer a question about the content of one page.

    Args:
        rows: the rows the SPARQL template returned.
        page: the page number that was asked for.
        wanted: the content types the question asked for (empty = all).
        title: the title of the scope, e.g. "Lớp 3 Tập 1".
        unit_title: the title of the Unit the page belongs to, e.g.
            "Break time activities".
        unit_number: the number of the Unit the question named.
    """
    wanted = wanted or []
    if not rows:
        note = _missing_note(rows, wanted)
        head = f"Trang {page}" if page else "Trang được hỏi"
        return f"{head}: {note}"

    sections = _group(rows)
    lines: list[str] = []
    head = f"Trang {page}" if page else "Trang được hỏi"
    if title:
        lines.append(f"{head} — {title}")
    else:
        lines.append(head)

    # The Unit the page belongs to — the question "which Unit is this
    # page of?" is answered by the graph, not guessed.
    unit_label = _owner_unit_label(
        rows, unit_title=unit_title, unit_number=unit_number
    )
    if unit_label:
        lines.append(f"Thuộc Unit: {unit_label}")

    # A page number exists in several books.  When the rows come from
    # more than one PDF, the answer has to say so — otherwise the user
    # reads the content of the wrong book.
    pdfs = _distinct_pdfs(rows)
    if len(pdfs) > 1:
        lines.append(
            "Trang này tồn tại trong "
            + str(len(pdfs))
            + " tập sách: "
            + ", ".join(pdfs[:6])
            + ". Nội dung dưới đây gộp từ các tập — hãy chỉ rõ tập nếu bạn cần."
        )

    if wanted:
        wanted_labels = ", ".join(
            _CONTENT_LABELS.get(w, w) for w in wanted
        )
        lines.append(f"Nội dung được hỏi: {wanted_labels}.")

    # The blocks are the raw page text: they carry the sentences the
    # teacher actually wants to read out.  They are printed **once**,
    # last, so the structured kinds come first — the SourceBlock group
    # is therefore skipped in the loop below (it would print the same
    # items twice).
    block_section = next(
        (s for s in sections if s.kind == "SourceBlock"), None
    )
    for section in sections:
        if section.kind == "SourceBlock":
            continue
        items = section.items[:25]
        suffix = f" ({len(section.items)} mục)" if len(section.items) > len(items) else ""
        lines.append("")
        lines.append(f"**{section.label}**{suffix}:")
        for item in items:
            lines.append(f"  - {item}")

    if block_section and block_section.items:
        lines.append("")
        lines.append("**Nội dung trên trang:**")
        for item in block_section.items[:40]:
            lines.append(f"  - {item}")

    provenance = _provenance_line(rows)
    if provenance:
        lines.append("")
        lines.append(provenance)

    # An honest note: the question asked for a kind that is not there.
    present = {s.kind for s in sections}
    asked_kinds = {
        "vocabulary": "VocabularyItem",
        "dialogue": "Dialogue",
        "activity": "Activity",
        "exercise": "Exercise",
        "track": "Track",
        "review": "Review",
    }
    absent = [
        _CONTENT_LABELS[w]
        for w in wanted
        if asked_kinds.get(w) and asked_kinds[w] not in present
    ]
    if absent:
        lines.append("")
        lines.append(
            "Lưu ý: KB không ghi nhận "
            + ", ".join(absent)
            + " cho trang này (chỉ có nội dung văn bản và các thực thể liên quan)."
        )

    return "\n".join(lines).strip()


def build_unit_answer(
    rows: list[dict[str, str]],
    *,
    unit: int | None = None,
    title: str = "",
) -> str:
    """Concise source-backed unit overview: no OCR numbering as vocabulary or tasks."""
    if not rows:
        head = f"Unit {unit}" if unit is not None else "Unit được hỏi"
        return f"{head}: KB chưa có dữ liệu cho Unit này."

    import re

    # A standalone Review may be attached to the previous Unit by OCR
    # structure recovery. Once that explicit heading starts, subsequent
    # SourcePages must not be described as content of the requested Unit.
    review_pages = [int(_page_of(row)) for row in rows
                    if _page_of(row).isdigit()
                    and _kind_of(row) in ("Section", "Review")
                    and re.match(r"^(?:Review\s*\d+|Self[- ]check|Fun\s*time\s*\d*)$",
                                 _label_of(row), re.I)]
    review_boundary = min(review_pages) if review_pages else None
    if review_boundary is not None:
        rows = [row for row in rows if not _page_of(row).isdigit()
                or int(_page_of(row)) < review_boundary]

    def clean(kind: str, label: str) -> str | None:
        label = re.sub(r"\s+", " ", label or "").strip()
        if not label or not re.search(r"[A-Za-z]", label):
            return None
        if re.fullmatch(r"[\(\[]?\d{1,3}[\)\].]?|[a-d]\.?", label, re.I):
            return None
        if kind in ("VocabularyItem", "GrammarPoint", "SentencePattern"):
            if len(label) < 2 or re.match(r"^\d+\s*[).]?\s*$", label):
                return None
            if kind == "VocabularyItem":
                if label.endswith(","):
                    return None  # OCR sign-offs / truncated comma fragments
                if re.match(r"^[\d(\[]", label) and not re.search(r"[A-Za-z]{2,}", label):
                    return None
            else:
                # OCR answer options and unfinished words are not grammar
                # rules or complete sentence patterns.
                if kind == "SentencePattern" and not label[0].isupper():
                    return None
                if (re.match(r"^(?:\d+[.)]|[a-d][.):])\s*", label, re.I)
                        or len(label.split()) < 4 or len(label) > 180
                        or not re.search(r"[.!?]$", label)):
                    return None
        if kind == "Exercise":
            # ex:Exercise often represents only a multiple-choice option.
            # A fragment such as "2. Peter wants to" is NOT a complete task.
            if len(label) < 12 or not re.search(r"[.!?…]$", label):
                return None
        if kind == "Activity" and len(label) < 4:
            return None
        return label

    buckets: dict[str, list[str]] = {}
    dropped = 0
    for row in rows:
        kind = _kind_of(row)
        if kind not in ("Lesson", "Activity", "Exercise", "VocabularyItem",
                        "SentencePattern", "GrammarPoint", "Review", "Section"):
            continue
        raw = _label_of(row)
        value = clean(kind, raw)
        if value is None:
            dropped += 1
            continue
        found = buckets.setdefault(kind, [])
        if value.casefold() not in {x.casefold() for x in found}:
            found.append(value)

    unit_titles = [(r.get("unitTitle") or "").strip() for r in rows
                   if (r.get("unitTitle") or "").strip()]
    title = title or (unit_titles[0] if unit_titles else "")
    head = f"Unit {unit}" if unit is not None else "Unit được hỏi"
    # Never claim a generic book label is the official title of this Unit.
    if title and not re.match(r"^global success (?:grade|lớp)", title, re.I):
        head += f" — {title}"
    lines = [head]
    layout = [
        ("Lesson", "Bài học", 8),
        ("Activity", "Hoạt động luyện tập", 8),
        ("Exercise", "Bài tập có văn bản đủ rõ", 8),
        ("VocabularyItem", "Từ vựng", 18),
        ("SentencePattern", "Mẫu câu trích từ PDF (không phải đáp án chuẩn)", 8),
        ("GrammarPoint", "Ví dụ liên quan ngữ pháp (OCR, chưa xác nhận là quy tắc)", 5),
        ("Review", "Ôn tập", 4),
        ("Section", "Mục bổ sung", 4),
    ]
    for kind, label, maximum in layout:
        values = buckets.get(kind, [])
        if kind == "Lesson":
            values.sort(key=lambda text: int(re.search(r"\d+", text).group())
                        if re.search(r"\d+", text) else 999)
        elif kind == "VocabularyItem":
            values.sort(key=str.casefold)
        if not values:
            continue
        lines.extend(("", f"**{label}**:"))
        lines.extend(f"  - {item}" for item in values[:maximum])
        if len(values) > maximum:
            lines.append(f"  Hiển thị một phần danh sách. Có thể hỏi riêng {label.lower()} để xem tiếp.")
    if not buckets.get("GrammarPoint") and not buckets.get("SentencePattern"):
        lines.extend(("", "**Ngữ pháp / Mẫu câu**:",
                      "Chưa có mục đủ rõ để trích dẫn trong bản tóm tắt Unit; "
                      "không tự suy ra quy tắc từ các mảnh OCR."))
    pages = sorted({int(page) for r in rows for page in [_page_of(r)]
                    if page.isdigit()})
    if pages:
        lines.extend(("", "Trang PDF tham chiếu: " +
                      ", ".join(str(p) for p in pages[:20]) + "."))
    provenance = _provenance_line(rows)
    if provenance and any(r.get("pdf") or r.get("block") for r in rows):
        lines.extend(("", provenance))
    if dropped:
        lines.extend(("", "Lưu ý: đã ẩn các ký hiệu số và mảnh OCR thiếu nội dung "
                      "khỏi phần tóm tắt; dữ liệu nguồn vẫn được giữ nguyên. "
                      "Một mục OCR rời rạc không được coi là đề bài hoàn chỉnh."))
    return "\n".join(lines).strip()


def build_book_answer(
    rows: list[dict[str, str]],
    *,
    slug: str = "",
    title: str = "",
) -> str:
    """Answer a question about one Book (its units and its extent)."""
    if not rows:
        name = title or slug
        return f"KB chưa có dữ liệu cho sách {name}."

    units: list[str] = []
    unit_count = ""
    pages = ""
    for row in rows:
        num = (row.get("num") or "").strip()
        label = (row.get("label") or "").strip()
        if num:
            entry = f"Unit {num}"
            if label and label != f"Unit {num}":
                entry += f" — {label}"
            if entry not in units:
                units.append(entry)
        if row.get("unitCount"):
            unit_count = row["unitCount"]
        if row.get("pages"):
            pages = row["pages"]

    lines: list[str] = []
    head = title or slug
    lines.append(f"{head}:")
    if units:
        lines.append("- Các Unit: " + ", ".join(units[:25]))
    else:
        lines.append("- KB chưa ghi nhận Unit nào cho tập sách này.")
    if unit_count:
        lines.append(f"- Số Unit: {unit_count}")
    if pages:
        lines.append(f"- Các trang đã nạp: {pages}")

    provenance = _provenance_line(rows)
    if provenance:
        lines.append("")
        lines.append(provenance)
    return "\n".join(lines).strip()


def build_content_answer(
    rows: list[dict[str, str]],
    *,
    scope: str,
    content_type: str = "",
    page: int | None = None,
    unit: int | None = None,
    lesson: int | None = None,
    title: str = "",
    unit_title: str = "",
) -> str:
    """Answer a question about one content type inside a scope."""
    wanted = [content_type] if content_type else []
    if scope == "page":
        return build_page_answer(
            rows,
            page=page,
            wanted=wanted,
            title=title,
            unit_title=unit_title,
            unit_number=unit,
        )
    if scope == "unit":
        return build_unit_answer(rows, unit=unit, title=title)
    if not rows:
        what = _CONTENT_LABELS.get(content_type, content_type or "noi dung")
        if scope == "lesson" and lesson is not None:
            return f"KB chưa có dữ liệu {what} cho lesson {lesson}."
        if unit is not None:
            return f"KB chưa có dữ liệu {what} cho Unit {unit}."
        return f"KB chưa có dữ liệu {what}."

    sections = _group(rows)
    lines: list[str] = []
    what = _CONTENT_LABELS.get(content_type, content_type or "noi dung")
    if scope == "lesson":
        head = f"Lesson {lesson}"
    elif unit is not None:
        head = f"Unit {unit}"
    else:
        head = "Ket qua"
    lines.append(f"{head} — {what}:")
    for section in sections:
        items = section.items[:25]
        suffix = (
            f" ({len(section.items)} mục)"
            if len(section.items) > len(items)
            else ""
        )
        lines.append("")
        lines.append(f"**{section.label}**{suffix}:")
        for item in items:
            lines.append(f"  - {item}")
    provenance = _provenance_line(rows)
    if provenance:
        lines.append("")
        lines.append(provenance)
    return "\n".join(lines).strip()


__all__ = [
    "AnswerSection",
    "build_book_answer",
    "build_content_answer",
    "build_page_answer",
    "build_unit_answer",
]
