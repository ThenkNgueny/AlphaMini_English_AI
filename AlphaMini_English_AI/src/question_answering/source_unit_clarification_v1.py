"""Clarification of named Unit titles with ambiguous physical PDF sources.

The text parser decides only whether a clarification was requested. Exact
candidate Units/grades/pages come from the existing validated Fuseki catalogue
resolver; it never guesses what the title means or consults a fixed title map.
"""
from __future__ import annotations
from src.data_source import source_dataset_path, dataset_path as resolve_dataset_path, datasets_root
from dataclasses import replace
import re

from .intent_classifier import IntentDecision
from .source_unit_reverse_title_v3 import (
    ReverseUnitTitleRequest, _QUOTES, answer_reverse_unit_title,
)

_CUE = re.compile(
    r"(?i)(?:\bclarif(?:y|ication)?\b|\bwhich\s+(?:grade|volume|book)\b|"
    r"\bwhat\s+needs\s+clarification\b|\bi\s+want\s+(?:to\s+(?:learn|study)\s+)?unit\b|"
    r"cần\s+làm\s+rõ|can\s+lam\s+ro|"
    r"tôi\s+muốn\s+học\s+unit|toi\s+muon\s+hoc\s+unit|"
    r"\blớp\s+nào\b|\btập\s+nào\b)"
)
_SPECIFIC_GRADE = re.compile(
    r"(?i)\b(?:lớp|khối|grade|class)\s*(?:1[0-2]|[1-9])\b"
)
_SPECIFIC_VOLUME = re.compile(
    r"(?i)\b(?:tập|quyển|volume|vol)\s*[12]\b"
)


def parse_unit_clarification(question: str) -> str | None:
    if not question or not 8 <= len(question) <= 450:
        return None
    plural_locations = bool(re.search(r"(?i)\b(?:các|những|multiple|all)\s+units?\b|\bwhich\s+grades\b", question))
    if plural_locations and parse_unit_title_locations(question) is not None:
        return None
    if not _CUE.search(question):
        return None
    # This is a Unit-title resolver; do not hijack a lexical word just
    # because the question also mentions the grade of occurrence.
    if not re.search(r"(?i)\bunit\b|\bbài\s+học\b",question):
        return None
    # Explicit grade plus volume is already a unique requested source scope.
    if _SPECIFIC_GRADE.search(question) and _SPECIFIC_VOLUME.search(question):
        return None
    quoted = _QUOTES.findall(question)
    if len(quoted) != 1:
        return None
    title = (quoted[0][0] or quoted[0][1]).strip()
    return title if 3 <= len(title) <= 110 and "\n" not in title else None


def answer_unit_clarification(service, question: str, title: str):
    result = answer_reverse_unit_title(
        service, question,
        ReverseUnitTitleRequest(explicit_titles=(title,)),
    )
    if result.error or len(result.rows) > 1:
        if not result.rows:
            return result  # No evidence: do not fabricate a choice.
        # Prefer the actual printed title at the top of the page instead
        # of the duplicate running header at the bottom of the page.
        source_rows=[prefer_exact_unit_title_sourceblock(row)
                     for row in result.rows]
        choices="\n".join(
            f"- Lớp {row['grade']}, tập {row['volume']}, "
            f"Unit {row['unit_number']} ({row['unit_title']}), "
            f"trang PDF {row['page']}, SourceBlock {row['block']}."
            for row in source_rows
        )
        # Ambiguity is a legitimate clarification, not a transport failure.
        answer = (
            f"Unit '{title}' có thể thuộc nhiều sách Global Success. "
            "Bạn muốn học lớp nào, tập nào? "
            "(Which grade and volume?)\n\n"
            + choices
        )
        return replace(
            result, rows=source_rows, answer_text=answer, error=None,
            intent=IntentDecision(
                "CLARIFICATION_NEEDED", 0.99,
                "duplicate_verified_unit_title_request_needs_grade_volume",
            ),
        )
    return result



def parse_unit_title_locations(question: str) -> str | None:
    """Identify explicit cross-book title lookup, not ordinary Unit content."""
    if not question or not 8 <= len(question) <= 450:
        return None
    if not re.search(r"(?i)\bunits?\b", question):
        return None
    if not re.search(r"(?i)(?:grades?|volumes?|classes?|lớp|tập|khối)", question):
        return None
    if not re.search(r"(?i)(?:titled|named|called|tên|ten)", question):
        return None
    matches = _QUOTES.findall(question)
    if len(matches) != 1:
        return None
    title = (matches[0][0] or matches[0][1]).strip()
    return title if 2 <= len(title) <= 110 else None


def answer_unit_title_locations(service, question: str, title: str):
    """List all exact physical-book Unit matches, not an arbitrary choice."""
    result = answer_reverse_unit_title(
        service, question, ReverseUnitTitleRequest(explicit_titles=(title,))
    )
    if not result.rows:
        return result
    rows = [prefer_exact_unit_title_sourceblock(row) for row in result.rows]
    lines = [f"Các Unit có đúng tiêu đề '{title}' trong nguồn PDF đã đăng ký:"]
    for row in rows:
        lines.append(
            f"- Lớp {row['grade']}, tập {row['volume']}, "
            f"Unit {row['unit_number']} — {row['unit_title']}; "
            f"trang PDF {row['page']}, SourceBlock {row['block']}."
        )
    if service.context is not None:
        service.context.unit_title_pending = None
    return replace(
        result, rows=rows, answer_text="\n".join(lines), error=None,
        intent=IntentDecision(
            "FIND_UNIT_BY_TITLE", .99, "verified_multibook_title_listing",
        ),
    )


def prefer_exact_unit_title_sourceblock(row: dict, *, root=None) -> dict:
    """Prefer the visually printed title block over the page's running head.

    A matched Unit can have both "Jobs" at the top and "Unit 12 - Jobs"
    in the footer. Both are real SourceBlocks, but the printed exact title
    is the strongest title evidence. Search ONLY the registered same-PDF,
    same-page Dataset, never arbitrary query text or a different source.
    """
    import json
    from pathlib import Path

    base=Path(root) if root else Path(__file__).resolve().parents[2]
    graph=str(row.get("graph",""))
    sha=graph.removeprefix("urn:alphamini:kb-v3:source:")
    if len(sha)!=64 or not all(x in "0123456789abcdef" for x in sha):
        return row
    reg=base/"data/collections/official_sources.json"
    if not reg.is_file():
        return row
    official={x["source_sha256"]:x["dataset_id"] for x in
              json.loads(reg.read_text("utf8"))["sources"]}
    dataset_id=official.get(sha)
    if not dataset_id:
        return row
    path=resolve_dataset_path(dataset_id,project_root=base)
    if not path.is_file():
        return row
    doc=json.loads(path.read_text("utf8"))
    if doc.get("source_sha256")!=sha or doc.get("dataset_id")!=dataset_id:
        return row
    title=" ".join(str(row.get("unit_title","")).casefold().split())
    if not title:
        return row
    try:
        page=int(row.get("page"))
    except (ValueError,TypeError):
        return row
    matched=[]; split=[]
    for record in doc.get("pages",[]):
        if int(record.get("page_number") or 0)!=page:
            continue
        blocks=record.get("blocks",[])
        for block in blocks:
            content=" ".join(str(block.get("normalized_text") or block.get("text") or "").casefold().split())
            if content==title and block.get("content_subtype")!="running_head":
                matched.append(block)
        if not matched:
            def text(block):
                return " ".join(str(block.get("normalized_text") or block.get("text") or "").casefold().split())
            def bounds(block):
                layout=block.get("layout") or {}
                b=layout.get("bbox") or []
                if len(b)!=8 or not layout.get("page_height"):
                    return None
                return min(b[::2]), min(b[1::2]), max(b[::2]), max(b[1::2]), float(layout["page_height"])
            # Multi-line headings: exact text, adjacent top-of-page lines
            # in the same column, excluding running footers and body quotes.
            for first in blocks:
                first_text=text(first); f=bounds(first)
                if not first_text or not title.startswith(first_text+" ") or not f or f[1]>.2*f[4]:
                    continue
                if first.get("content_type") not in {"heading","needs_review","other"} or first.get("content_subtype")=="running_head":
                    continue
                for second in blocks:
                    t=bounds(second)
                    if text(second)!=title[len(first_text)+1:] or not t or second.get("content_subtype")!="continuation_line":
                        continue
                    if (0<t[1]-f[1]<.1*f[4] and -.03*f[4]<t[1]-f[3]<.05*f[4]
                            and min(f[2],t[2])-max(f[0],t[0])>=.6*min(f[2]-f[0],t[2]-t[0])):
                        split.append((first,second))
        break
    if not matched and len(split)!=1:
        return row
    block=min(matched,key=lambda b:(int((b.get("layout") or {}).get("reading_order") or 99999),
                                   b.get("block_id",""))) if matched else split[0][0]
    out=dict(row)
    out["block"]=block["block_id"]
    out["label"]=block.get("normalized_text") or block.get("text") or row.get("unit_title")
    if not matched:
        out["source_blocks"]=[b["block_id"] for b in split[0]]
        out["source_type"]="source_pdf_exact_multiline_unit_title"
    else:
        out["source_type"]="source_pdf_exact_printed_unit_title"
    out["title_anchor_status"]="VERIFIED_DATASET_SAME_PAGE_NOT_HUMAN_GOLD"
    return out
