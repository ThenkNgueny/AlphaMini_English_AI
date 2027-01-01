"""Shared learner-facing coursework enrichment; source-scoped and no answer leakage."""
from __future__ import annotations
import re
from .semantic_facets_v3 import fold

def wants_answers(question,semantic=None):
    q=fold(question)
    # Bind negation to the requested answer facet, not another request
    # such as "không lấy bài nghe" or the folded phrase "nội dung".
    answer=r"(?:dap an|loi giai|answer(?:s| key)?|solution(?:s)?)"
    vn=r"(?<!noi )\b(?:khong|chua|dung|cam)\s+(?:(?:can|muon|lay|cho|dua|hien|thi|show|kem|co|viet|noi|doc|gui|them|cong bo|cung cap)\s+){0,4}"
    en=r"\b(?:without|hide|omit|no|not|don t|do not)\s+(?:(?:show|provide|give|include|display|reveal|the|any|correct)\s+){0,4}"
    if re.search(r"(?:"+vn+"|"+en+")"+answer+r"\b",q):
        return False
    return bool(getattr(semantic,"asks_for_answers",False) or
        re.search(r"\b(?:dap an|loi giai|answer key|correct answers?|solutions?|solve)\b",q))

def canonical_row(row,section=None):
    r=dict(row)
    if not r.get("block"):
        r["block"]=next((b["block"] for b in r.get("instruction_blocks",[]) if b.get("block")),None)
    if not r.get("section_id"):
        sec=section or {}
        kind=sec.get("kind") or r.get("section")
        num=sec.get("number")
        if r.get("unit") is not None:
            r["section_id"]=f"unit-{r['unit']}"
            r["section"]="unit"
        elif kind and num is not None:
            r["section_id"]=f"{kind}-{num}"
        elif sec.get("id"):
            r["section_id"]=sec["id"]
    return r

def verified_answer(row,readback):
    from .coursework_answer_key_v1 import answer_key
    try:
        result=answer_key(row)
        if not result or result.get("status") not in ("source_derived","source_derived_partial","open_response","printed_key"):return None
        evidence=result.get("evidence") or []
        if not evidence or any(e.get("graph")!=row["graph"] or e.get("grade")!=row["grade"] or e.get("volume")!=row["volume"]
            or not readback(e["graph"],e["block"],e["text"],e["page"]) for e in evidence):return None
        return result
    except (OSError,ValueError,KeyError,TypeError):return None

def add_audio(row,readback):
    from .coursework_audio_link_v1 import enrich_audio
    out=enrich_audio(row)
    # Track proof is rechecked by the module against the immutable dataset and TXT hash.
    return out

def wants_explanations(question):
    return bool(re.search(r"\b(?:giai thich|vi sao|tai sao|loi giai chi tiet|explain|why|step by step|show working)\b",fold(question)))

def support_lines(row,show_answers=False,*,explain=False):
    lines=[]
    for link in row.get("audio_links",[]):
        track_label="Track" if link.get("printed_track_verified") else "Track gợi ý"
        lines.append(f"**Bản nghe bằng văn bản:** {track_label} {link['track_number']} (PDF trang {link['page']}).")
    continuation=row.get("exercise_continuation_blocks") or []
    if continuation:lines.extend(["","**Phần tiếp theo của đề bài:**",*("- "+b["text"] for b in continuation)])
    refs=row.get("exercise_reference_blocks") or []
    if refs:
        lines.extend(["","**Văn bản tham chiếu để làm bài:**",*("- "+b["text"] for b in refs)])
    if show_answers:
        key=row.get("source_answer_key")
        if not key and (row.get("open_prompt_verified") or row.get("text_answer_status")=="open_written_response"):
            lines.append("**Đáp án:** Bài viết mở, không có một đáp án cố định.")
        elif not key and row.get("text_answer_status")=="open_nonunique_text":
            lines.append("**Đáp án:** Có nhiều cách trả lời hợp lý, không chỉ một đáp án duy nhất.")
        elif not key:
            lines.append("**Đáp án:** Chưa đủ căn cứ để xác định đáp án cho bài này.")
        elif key["status"]=="open_response":
            lines.append("**Đáp án:** Bài này có câu trả lời mở; không có một đáp án cố định.")
        else:
            title={"source_derived":"Đáp án suy ra từ nguồn sách","source_derived_partial":"Đáp án phần có đủ căn cứ","printed_key":"Đáp án in trong sách"}[key["status"]]
            lines.extend(["",f"**{title}:**"])
            for a in key.get("answers",[]):
                lines.append(f"- Câu {a['number']}: {a['answer']}")
            # The exercise heading already carries the PDF page; the
            # answer title distinguishes source-derived vs printed keys.
            # Retain the full evidence and explanation in the stored key.
            exp=str(key.get("explanation") or "").strip()
            if explain and exp and not exp.startswith("Lời giải biên soạn từ câu hỏi"):
                lines.append(exp)
    return lines

def enrich_task(row, *, readback, show_answers=False, section=None, allow_content=True):
    from .coursework_content_enrichment_v1 import enrich_content
    r=canonical_row(row,section)
    # Named-section callers may pass a membership-constrained readback.
    if allow_content:
        r=enrich_content(r,readback=readback)
    r=add_audio(r,readback)
    r.pop('source_answer_key',None)
    r.pop('exercise_reference_blocks',None)
    r.pop('exercise_continuation_blocks',None)
    from .coursework_answer_key_v1 import classify_text_answer
    decision=classify_text_answer(r)
    if decision and all(readback(b["graph"],b["block"],b["text"],b["page"]) for b in decision.get("instruction_evidence",[])):
        r["text_answer_status"]=decision["status"]
    candidate=verified_answer(r,readback)
    if candidate:
        visible={b.get("block") for b in r.get("content_blocks",[])}
        continuation=[b for b in candidate.get("continuation_blocks",[]) if b.get("block") not in visible and
                      readback(b["graph"],b["block"],b["text"],b["page"])]
        if continuation:r["exercise_continuation_blocks"]=continuation
        if candidate.get("reference_resolved"):
            refs=[b for b in candidate.get("reference_blocks",[]) if b.get("block") not in visible and
                  readback(b["graph"],b["block"],b["text"],b["page"])]
            if refs:r["exercise_reference_blocks"]=refs
        if show_answers:r['source_answer_key']=candidate
    from .coursework_student_layout_v1 import apply_student_layout
    return apply_student_layout(r,readback)


_TEXT_DEPENDENCIES={"audio","image","possible_image","partner","referenced_context",
                    "task_content","source_readback_gap"}
def wants_text_only(question):
    q=fold(question)
    return bool(re.search(r"\b(?:van ban|text only|written exercises?|text based|only text)\b",q) or
        re.search(r"\b(?:khong|bo|loai|without|exclude|no)\b.{0,36}\b(?:bai nghe|nghe am thanh|listening|audio|pictures?|images?|hinh anh)\b",q))

def text_candidate_row(row):
    """Conservative explicit text-only selection. Do not turn source fragments into exercises."""
    from .coursework_content_enrichment_v1 import enrich_content,is_section_heading,is_learning_outcome
    from .coursework_answer_key_v1 import answer_key,classify_text_answer
    decision=classify_text_answer(row)
    if decision and decision["status"].startswith("excluded_"):return None
    if is_section_heading(row) or is_learning_outcome(row):return None
    label=fold(row.get("label","")).replace(" ","")
    # OCR may join words and hide a partner/speech flag. Only reject explicit
    # dependency instructions, not normal written dialogue or reading.
    if re.match(r"^\d*(?:workinpairs|workingroups|interview(?:your|a|the)|askandanswer|listen|chant|sing|draw|colour|color)",label):
        return None
    if set(row.get("missing",[])) & (_TEXT_DEPENDENCIES-{"task_content"}):return None
    r=enrich_content(row)
    if set(r.get("missing",[])) & _TEXT_DEPENDENCIES:return None
    if decision:r["text_answer_status"]=decision["status"]
    if r.get("open_prompt_verified") and r.get("instruction_blocks"):return r
    if not r.get("content_lines") or not r.get("content_blocks"):return None
    # Exact source candidates, complete source-derived keys, or visual text
    # restoration are sufficient to present as a text-only candidate.
    # Other OCR fragments still require layout review.
    key=answer_key(r)
    from .coursework_student_layout_v1 import apply_student_layout
    visual=apply_student_layout(r,None)
    reviewed_text=bool(visual.get("student_layout_reviewed") and not (set(visual.get("missing",[])) & _TEXT_DEPENDENCIES))
    if not (r.get("status")=="text_candidate" or
            (key and key.get("status")=="source_derived") or
            r.get("content_provenance")=="MODEL_VISUAL_LAYOUT_NOT_HUMAN_GOLD" or reviewed_text):
        return None
    # Retain the raw row for independently validated answer-key readback.
    return r

def text_structure_eligible(row,raw_by_anchor):
    a=row.get("block") or next((b["block"] for b in row.get("instruction_blocks",[]) if b.get("block")),None)
    raw=raw_by_anchor.get((row.get("graph"),a))
    if raw is None or raw.get("page")!=row.get("page"):return False
    if row.get("action") in {"listen","sing","chant"} or row.get("layout_kind")=="audio_choice":return False
    if any(re.search(r"(?i)âm thanh|bản ghi|hình gốc",str(n)) for n in row.get("missing_notes",[])):return False
    return bool(text_candidate_row(raw))

def unique_text_rows(rows):
    from .coursework_answer_key_v1 import answer_key
    selected={}
    for r in rows:
        key=answer_key(r)
        identity=(r.get("graph"),(key or {}).get("source_alias_of") or r.get("block"))
        current=selected.get(identity)
        # Prefer the visually recovered complete layout when two OCR anchors
        # identify the same printed problem.
        if current is None or (r.get("content_provenance")=="MODEL_VISUAL_LAYOUT_NOT_HUMAN_GOLD" and current.get("content_provenance")!="MODEL_VISUAL_LAYOUT_NOT_HUMAN_GOLD"):
            selected[identity]=r
    return list(selected.values())
