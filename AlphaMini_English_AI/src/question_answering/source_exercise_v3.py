"""Source-grounded page exercise/activity retrieval for v3 educational PDFs.

Many pages contain *exercise directions* as SourceBlocks of type
"instruction" or headings ("Let's talk"), not class ex:Exercise.
Do not equate an empty typed-Exercise graph query with a missing page.
"""
from __future__ import annotations

import re

from src.question_answering.entity_linker import EntityLinkingResult
from src.question_answering.graph_scope import resolve_scope
from src.question_answering.intent_classifier import IntentDecision
from src.question_answering.service import QAResult, QAService

_LETS = re.compile(r"^\s*let['’]?s\b", re.IGNORECASE)
_SOURCE_TASK_PROMPT = re.compile(
    r"^\s*(?:let['’]?s|listen|read|look|write|ask|answer|complete|"
    r"choose|tick|match|fill|draw|circle|point|say)\b", re.I,
)
_REQUEST_SOLUTION = re.compile(
    r"\b(?:giải|giai|đáp\s*án|dap\s*an|solve|answer\s*key|solutions?)\b", re.I,
)
_NUMERIC_MARKER = re.compile(r"^\s*([1-9]|1[0-9])\.?\s*$")


def _exercise_blocks_query(page: int, graph_uris: list[str]) -> str:
    """Request all source blocks, in original block-id order, at one PDF page."""
    if not (1 <= page <= 10000):
        raise ValueError("Invalid PDF page")
    if not graph_uris:
        raise ValueError("No verified source graph for the selected book/page")
    values = " ".join(f"<{uri}>" for uri in sorted(set(graph_uris)))
    return f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT ?g ?blockId ?label ?sourceKind ?pageNum ?pdf WHERE {{
  VALUES ?g {{ {values} }}
  GRAPH ?g {{
    ?page a ex:SourcePage ; ex:pageNumber ?pageNum .
    FILTER (?pageNum = {page})
    OPTIONAL {{ ?page ex:pdfFilename ?pdf }}
    ?block a ex:SourceBlock ;
           ex:partOfPage ?page ;
           ex:sourceBlockId ?blockId ;
           ex:labelEn ?label ;
           ex:sourceContentType ?sourceKind .
  }}
}}
ORDER BY ?g ?blockId
LIMIT 500"""


def _activity_candidates(records: list[dict[str, str]]) -> list[dict[str, str]]:
    """Infer activity spans from printed source labels; don't fake OWL types."""
    by_graph: dict[str, list[dict[str, str]]] = {}
    for row in records:
        by_graph.setdefault(row.get("g", ""), []).append(row)

    chosen: list[dict[str, str]] = []
    for graph, blocks in by_graph.items():
        blocks = sorted(blocks, key=lambda r: r.get("blockId", ""))
        for i, row in enumerate(blocks):
            kind = row.get("sourceKind", "").lower().strip()
            label = row.get("label", "").strip()
            qualifies = (
                kind == "instruction" and len(label) >= 7
                or kind == "exercise" and len(label) >= 7
                or kind in ("heading", "other")
                   and len(label) <= 110 and bool(_SOURCE_TASK_PROMPT.match(label))
            )
            if not qualifies:
                continue

            numbered = None
            if i:
                prev = blocks[i - 1]
                if prev.get("sourceKind") in ("other", "exercise"):
                    matched = _NUMERIC_MARKER.match(prev.get("label", ""))
                    if matched:
                        numbered = matched.group(1)
            # The next source blocks MAY carry answer options or a reading
            # passage. They are only nearby OCR context, not certified task
            # membership or a correct answer key.
            neighbors = []
            for peer in blocks[i+1:i+15]:
                peer_text = peer.get("label", "").strip()
                if peer_text and peer_text != label:
                    neighbors.append({
                        "block": peer.get("blockId", ""),
                        "text": peer_text,
                        "sourceContentType": peer.get("sourceKind", ""),
                    })
                if len(neighbors) >= 6:
                    break
            chosen.append({
                "context": neighbors,
                "g": graph,
                "kind": "Instruction" if kind != "exercise" else "Exercise",
                "label": label,
                "block": row.get("blockId", ""),
                "pageNum": row.get("pageNum", ""),
                "pdf": row.get("pdf", ""),
                "activity": numbered or "",
                "sourceContentType": kind,
            })
    return chosen


def source_page_exercises(
    service: QAService,
    question: str,
    *,
    entities: EntityLinkingResult,
    intent: IntentDecision,
) -> QAResult:
    """Read the exact requested book/page and describe real printed exercises."""
    entities = service._apply_context(entities)
    idx = service._graph_index()
    scope = resolve_scope(idx, entities, extra_graphs=service.graphs)
    page = int(entities.pages[0])
    graphs = [g for g in scope.graphs if g in idx.dataset_graphs]
    if not graphs:
        return QAResult(
            question=question,intent=intent,entities=entities,planned=None,
            sparql_query=None,rows=[],graphs=[],scope=scope,context=service.context,
            answer_text=(
                "Không tìm được graph nguồn của sách/trang được hỏi. "
                "Cần kiểm tra phạm vi lớp, tập và trạng thái đồng bộ Fuseki v3."
            ),
            error="source_scope_not_found",
        )

    sparql = _exercise_blocks_query(page, graphs)
    result = service.fuseki.query(sparql)
    records = service._bindings_to_rows(
        result.get("results", {}).get("bindings", [])
    )
    activities = _activity_candidates(records)
    source = (
        scope.book.label_en if scope.book else
        ", ".join(sorted(set(r.get("pdf", "") for r in records if r.get("pdf"))))
    )
    if not records:
        answer = (
            f"Không tìm được SourceBlock cho trang {page} trong phạm vi {source}. "
            "Đây là thiếu dữ liệu truy vấn/graph, chưa thể kết luận trang không có bài tập."
        )
        issue = "source_page_without_blocks"
    elif not activities:
        answer = (
            f"Trang {page} — {source}: đã tìm được {len(records)} SourceBlock "
            "nhưng không phát hiện chỉ dẫn bài tập được gán nhãn instruction, "
            "exercise hoặc tiêu đề hoạt động Let's. Cần kiểm tra taxonomy/mapping "
            "trước khi kết luận trang không có bài tập."
        )
        issue = "exercise_mapping_not_recognized"
    else:
        lines = [
            f"Trang PDF {page} (theo page_number trong Dataset) — {source}: "
            f"tìm được {len(activities)} chỉ dẫn "
            "bài tập/hoạt động dựa trên văn bản nguồn."
        ]
        for i, row in enumerate(activities, 1):
            number = row["activity"] or str(i)
            label = row["label"]
            lines.append(f"{number}. {label}")
            lines.append(f"   Nguồn: trang {page}, block {row['block']}.")
            for neighbor in row.get("context", []):
                lines.append(
                    f"   Văn bản gần đó (block {neighbor['block']}): {neighbor['text']}"
                )
            if re.search(r"[.!?][0-9]$", label):
                lines.append("   ⚠ Ký tự số cuối câu có thể bị dính do OCR; cần kiểm tra PDF.")
        lines.append(
            "Ghi chú: kết quả sử dụng số trang PDF; số trang in trên sách có thể khác. "
            "Đây là các hướng dẫn hoạt động từ văn bản PDF; "
            "hình ảnh và toàn bộ chi tiết bài tập dựa trên hình chưa được trích xuất. "
            "Không đồng nhất các chỉ dẫn này với OWL ex:Exercise đã kiểm duyệt; "
            "các block gần nhau chưa chắc nằm trong cùng một bài tập. "
            "Không tự xác nhận đáp án bài nghe/tranh khi thiếu nguồn."
        )
        if len(records) == 500:
            lines.append("⚠ Trang vượt giới hạn truy vấn 500 block; có thể chưa đầy đủ.")
        if _REQUEST_SOLUTION.search(question):
            lines.append(
                "Chưa có đáp án/answer key được xác minh bằng SourceBlock. "
                "Đây là đề bài OCR và ngữ cảnh, chưa phải lời giải chính thức."
            )
        answer = "\n".join(lines)
        issue = None

    return QAResult(
        question=question,intent=intent,entities=entities,planned=None,
        sparql_query=sparql,rows=activities,answer_text=answer,error=issue,
        raw_bindings=result.get("results", {}).get("bindings", []),
        graphs=graphs,scope=scope,context=service.context,
    )
