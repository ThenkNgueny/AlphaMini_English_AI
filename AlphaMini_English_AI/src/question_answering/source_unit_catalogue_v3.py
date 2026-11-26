"""Source-verifiable complete Unit catalogue across every requested book.

Unlike the legacy TongHop-only LIST_UNITS planner, source book graphs include
both volumes. Unit starts and titles are derived from source PDF headings and
checked against RDF ex:sourcePage by _unit_sections. No grade-specific lists.
"""
from __future__ import annotations

from collections import defaultdict
import json
import os
from pathlib import Path
import re

from .entity_linker import EntityLinkingResult
from .intent_classifier import IntentDecision
from .service import QAResult
from .source_typed_listing_v3 import _source_ranges
from .source_unit_keyword_v3 import _SOURCE, _unit_sections


_CONTEXT_REQUEST = re.compile(
    r"(?:chủ\s*đề|nội\s*dung\s*chính|trọng\s*tâm|"
    r"mục\s*tiêu\s*học|main\s*context|ngữ\s*cảnh\s*chính|"
    r"dạy\s*(?:gì|về\s*gì)|học\s*(?:gì|những\s*gì))",
    re.I,
)


def _profile_context_for_unit(row: dict) -> dict | None:
    """Read only same-PDF, same-Unit derived profile; never trust free text."""
    graph = row["graph"]
    if not _SOURCE.fullmatch(graph):
        return None
    root = Path(os.getenv("ALPHAMINI_UNIT_PROFILE_DIR",
                          "data/working/unit_profiles_v1"))
    path = root / graph.rsplit(":", 1)[-1] / (
        f"unit-{int(row['unit_number']):02d}.json"
    )
    if not path.is_file() or path.stat().st_size > 150000:
        return None
    try:
        profile = json.loads(path.read_text(encoding="utf-8"))
        if (profile.get("source_graph") != graph
                or int(profile["grade"]) != int(row["grade"])
                or int(profile["volume"]) != int(row["volume"])
                or int(profile["unit"]) != int(row["unit_number"])
                or profile.get("title", "").casefold() !=
                   row.get("unit_title", "").casefold()
                or len(profile.get("content_sha256", "")) != 64):
            return None
        ctx = profile.get("main_context") or {}
        if not str(ctx.get("schema", "")).startswith("main-context-"):
            return None
        if not ctx.get("summary_vi") or not ctx.get("evidence"):
            return None
        # Source title and SHA identity are validated; derived semantic claims
        # are still marked as requiring teacher review.
        return ctx
    except (ValueError, KeyError, TypeError, OSError):
        return None


def answer_source_unit_catalogue(
    service, question: str, *, entities: EntityLinkingResult,
    intent: IntentDecision,
) -> QAResult:
    def result(rows, answer, *, error=None, graphs=None, query=None):
        return QAResult(
            question=question, intent=intent, entities=entities,
            planned=None, sparql_query=query, rows=rows, graphs=graphs or [],
            answer_text=answer, error=error, context=service.context,
        )

    grades, volumes = set(entities.grades), set(entities.volumes)
    # A malformed grade reference ('sách lớp ̀') is NOT a request for all
    # 92 Units in the repository. Distinguish an omitted required number
    # from an intentional cross-grade catalogue query.
    if (re.search(r"\b(?:lớp|lop|grade|class)\b", question, re.I)
            and not grades
            and not re.search(r"(?:tất\s+cả\s+các\s+lớp|mọi\s+lớp|"
                              r"các\s+lớp|all\s+grades|all\s+classes)",
                              question, re.I)):
        return result([], "Bạn đã nhắc đến lớp nhưng chưa ghi số lớp. "
                      "Hãy bổ sung lớp 1 đến lớp 12.",
                      error="missing_grade")
    if len(grades) > 1 or len(volumes) > 1:
        return result([], "Vui lòng nêu rõ một lớp và tập cần liệt kê.",
                      error="ambiguous_unit_catalogue_scope")

    index = service._graph_index()
    books = {
        graph: index.dataset_books[graph][0]
        for graph in index.dataset_graphs
        if _SOURCE.fullmatch(graph) and index.dataset_books.get(graph)
        and (not grades or index.dataset_books[graph][0].grade in grades)
        and (not volumes or index.dataset_books[graph][0].volume in volumes)
    }
    if not books:
        return result([], "Không tìm thấy dữ liệu PDF cho lớp/tập được yêu cầu.",
                      error="source_scope_not_found")

    rdf = _source_ranges(service, sorted(books))
    validated = _unit_sections(service, sorted(books), rdf)
    entries = []
    for graph, section in validated.items():
        if graph not in books:
            continue
        book = books[graph]
        for page, kind, number, title in section.get("sections", []):
            if kind != "unit":
                continue  # Review, Fun time and front matter are not Units.
            label = f"Unit {number}" + (f" – {title}" if title else "")
            entries.append({
                "kind": "source_unit_catalogue", "unit": label,
                "unit_number": str(number), "unit_title": title or "",
                "grade": str(book.grade), "volume": str(book.volume),
                "page": str(page), "unit_start_page": str(page),
                "graph": graph, "block": section.get("heading_blocks", {}).get(
                    number, ""),
                "label": label, "display_label": label,
                "source_type": "source_pdf_unit_header",
            })
    if not entries:
        return result([], "Không xác minh được Unit từ tiêu đề PDF trong phạm vi này.",
                      error="unit_headings_not_verified")

    # A physical Unit belongs to one grade+volume, not simply a Unit number.
    # Deduplicate even if duplicate source registrations appear in the index.
    deduped = {}
    for row in sorted(entries, key=lambda r: (
            int(r["grade"]), int(r["volume"]),
            int(r["unit_number"]), int(r["page"]))):
        key = (row["grade"], row["volume"], row["unit_number"])
        deduped.setdefault(key, row)
    ordered = list(deduped.values())

    # EntityLinker currently does not populate requested_count for
    # expressions like "lấy 5 Unit"; parse the count attached to the
    # catalogue noun, not unrelated grade/volume numerals.
    requested = entities.requested_count
    if requested is None:
        match = re.search(r"(?<!\d)(\d{1,3})\s*(?:units?|bài\s+học)\b",
                          question, re.I)
        if match:
            requested = int(match.group(1))
    if (not entities.all_requested and isinstance(requested, int)
            and requested > 0):
        ordered = ordered[:requested]

    show_context = bool(_CONTEXT_REQUEST.search(question))
    if show_context:
        for row in ordered:
            context = _profile_context_for_unit(row)
            if context is not None:
                row["topic_vi"] = context.get("topic_vi") or ""
                row["main_context_vi"] = context["summary_vi"]
                row["context_status"] = context.get("status", "")
                row["context_evidence"] = context.get("evidence", [])[:6]
    grouped = defaultdict(list)
    for row in ordered:
        grouped[(row["grade"], row["volume"])].append(row)
    scope = (
        "lớp " + ", ".join(map(str, sorted(grades))) if grades
        else "kho Global Success"
    )
    lines = [f"Tìm thấy {len(ordered)} Unit có nguồn PDF trong {scope}:"]
    for (grade, volume), rows in sorted(grouped.items(),
                                       key=lambda item: tuple(map(int, item[0]))):
        lines.append(f"**Lớp {grade} – Tập {volume} ({len(rows)} Unit):**")
        for row in rows:
            label = row["unit"]
            if not row["unit_title"]:
                label += " (chưa xác minh được tên bài)"
            lines.append(f"- **{label}** — bắt đầu ở trang PDF {row['page']}.")
            if show_context:
                topic = row.get("topic_vi", "").strip()
                summary = row.get("main_context_vi", "").strip()
                if topic:
                    lines.append(f"  **Chủ đề:** {topic} (diễn giải tên bài).")
                if summary:
                    refs = sorted({int(e["page"]) for e in
                                   row.get("context_evidence", [])})
                    lines.append(
                        "  **Nội dung chính:** " + summary +
                        (" (Nguồn: trang PDF " +
                         ", ".join(map(str, refs[:5])) + ".)" if refs else "")
                    )
                else:
                    lines.append(
                        "  **Nội dung chính:** Chưa có hồ sơ ngữ nghĩa "
                        "được xác minh nguồn cho Unit này."
                    )
    if show_context:
        lines.append(
            "Các diễn giải chủ đề/nội dung được tổng hợp từ mẫu câu nguồn; "
            "cần giáo viên rà soát, không phải mục tiêu chính thức của sách."
        )
    if len(ordered) < len(deduped):
        lines.append(
            f"Đang hiển thị {len(ordered)}/{len(deduped)} Unit "
            "theo số lượng bạn yêu cầu."
        )
    # One actual Fuseki query that obtained all source heading evidence.
    query = next((v.get("sparql") for v in validated.values()
                  if v.get("sparql")), None)
    return result(
        ordered, "\n".join(lines),
        graphs=sorted({row["graph"] for row in ordered}), query=query,
    )
