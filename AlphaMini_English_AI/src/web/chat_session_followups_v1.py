"""Resolve elliptical lesson/lexical followups with SAME-SESSION physical evidence.

A previous assistant message alone is not a source: require saved scope, a
matching registered PDF SourceGraph and a previously verified SourceBlock.
Do not recover from other sessions/selected graphs/source modes or from text.
"""
from __future__ import annotations

import re


def _kind(question: str) -> str | None:
    q=" ".join(str(question or "").strip().casefold().split()).strip(" .?!")
    if re.fullmatch(r"(?:còn\s+)?(?:unit|bài)\s+(?:tiếp\s+theo|kế\s+tiếp)",q):
        return "next_unit"
    if re.fullmatch(r"(?:unit|bài)(?:\s+học)?\s+(?:đó|này)\s+(?:học\s+|nói\s+|có\s+)?(?:về\s+)?(?:gì|những\s+gì)",q):
        return "current_unit"
    if re.fullmatch(
        r"(?:cho|lấy|tìm)\s+(?:tôi\s+|em\s+|mình\s+)?"
        r"(?:(?:1|một|2|hai)\s+)?(?:câu\s+)?"
        r"(?:ví\s+dụ|câu\s+sử\s+dụng)\s+(?:của|với|cho)\s+"
        r"(?:nó|từ\s+đó)",q
    ):
        return "word_example"
    return None


def _recent_assistant(earlier: list[dict]):
    return next((message.get("meta") or {} for message in reversed(earlier)
                 if message.get("role")=="assistant"),None)


def _verified_scope(meta: dict, context, *, grade_scope=None, selected_graph=None):
    from src.rag.kb_adapter import KBDataReader
    from src.robot.learning_scope import registered_units
    if not isinstance(meta,dict) or meta.get("error") or not meta.get("evidence"):
        return None
    grade,unit=getattr(context,"grade",None),getattr(context,"unit",None)
    if type(grade) is not int or not 1<=grade<=12 or type(unit) is not int or not 1<=unit<=30:
        return None
    if grade_scope is not None and grade!=grade_scope:
        return None
    reader=KBDataReader()
    valid=[]
    for e in meta["evidence"][:100]:
        raw=e.get("raw") or {}
        if not isinstance(raw,dict):continue
        if str(raw.get("grade"))!=str(grade):
            continue
        volume=raw.get("volume")
        try:
            volume=int(volume)
            source=reader.registered_source(grade,volume)
        except (ValueError,TypeError,KeyError,OSError):
            continue
        graph="urn:alphamini:kb-v3:source:"+source.source_sha256
        if (raw.get("graph") or raw.get("source_graph"))!=graph:
            continue
        if selected_graph and selected_graph!=graph:
            continue
        # Require an existing physical SourceBlock in the exact source PDF.
        try:
            page=int(raw.get("page") or raw.get("pdf_page"))
            block_ids=raw.get("source_block_ids") or [raw.get("block")]
            if not isinstance(block_ids,list) or not block_ids:
                continue
            physical=reader._dataset(source)
            if not any(int(p.get("page_number") or 0)==page and
                       any(b.get("block_id") in block_ids
                           for b in p.get("blocks") or [])
                       for p in physical.get("pages") or []):
                continue
        except (ValueError,TypeError,KeyError,OSError):
            continue
        matched=[r for r in registered_units(grade)
                 if r["unit"]==unit and r["volume"]==volume]
        if matched:
            valid.append((grade,volume,unit,graph))
    return next(iter(set(valid))) if len(set(valid))==1 else None


def rewrite_followup(question: str, earlier: list[dict], context, *,
                     grade_scope=None, unit_scope=None, selected_graph=None):
    """Return (kind, safe_rewritten_query or None, explanation or None).

    Caller records raw user utterance BEFORE using the rewritten internal
    query; no unseen utterance or hallucinated Unit is persisted.
    """
    kind=_kind(question)
    if kind is None:return None,None,None
    meta=_recent_assistant(earlier)
    if kind=="word_example":
        term=getattr(context,"lexical_term",None)
        if not isinstance(term,str) or not re.fullmatch(r"[a-z][a-z' -]{0,39}",term,re.I):
            return kind,None,"Bạn muốn lấy ví dụ cho từ tiếng Anh nào? Hãy nêu rõ từ cần tra."
        if not isinstance(meta,dict) or meta.get("error") or not meta.get("evidence"):
            return kind,None,"Hãy xác định một từ đã có nguồn trước khi hỏi ví dụ của nó."
        from .chat_vocab_ordinal_memory import anchored_physical_row
        linked=[]
        for e in meta["evidence"][:60]:
            raw=e.get("raw") or {}
            if raw.get("word")!=term or not raw.get("graph"):
                continue
            if selected_graph and raw["graph"]!=selected_graph:
                continue
            if grade_scope is not None and str(raw.get("grade"))!=str(grade_scope):
                continue
            source=anchored_physical_row(raw)
            if source is not None:
                linked.append(source)
        if len({(x["graph"],int(x["grade"]),int(x["volume"]))
                for x in linked})!=1:
            return kind,None,"Chưa xác minh được từ vừa nhắc tới trong sách. Hãy nêu rõ từ cần lấy ví dụ."
        source=linked[0]
        grade,volume=int(source["grade"]),int(source["volume"])
        if unit_scope is not None and int(getattr(context,"unit",0) or 0)!=unit_scope:
            return kind,None,"Từ vừa chọn nằm ngoài Unit đang khóa. Hãy chọn lại bài học."
        return kind,f'Cho 1 câu ví dụ có từ "{term}" trong sách lớp {grade} tập {volume}',None
    scope=_verified_scope(meta,context,grade_scope=grade_scope,
                          selected_graph=selected_graph)
    if scope is None:
        return kind,None,"Bạn muốn hỏi Unit nào, thuộc lớp mấy? Hãy cho biết lớp và Unit hiện tại."
    grade,volume,unit,graph=scope
    if kind=="next_unit":
        if unit_scope is not None:
            return kind,None,f"Đang khóa Unit {unit_scope}. Hãy đổi Unit trong phần Chọn bài học trước."
        from src.robot.learning_scope import registered_units
        options=[item for item in registered_units(grade) if item["unit"]==unit+1]
        if len(options)!=1:
            return kind,None,f"Không tìm thấy Unit {unit+1} có nguồn xác minh của lớp {grade}."
        volume=options[0]["volume"]
        unit+=1
    return kind,f"Unit {unit} lớp {grade} tập {volume} học những gì?",None
