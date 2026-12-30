"""Source-bound authoring supplement for Grades 6–12, not textbook quotations."""
from __future__ import annotations
from functools import lru_cache
import json
from pathlib import Path
import re

from .source_grammar_printed_enrichment_v1 import READER, is_broad_grammar_question

ROOT=Path(__file__).resolve().parents[2]
INDEX=ROOT/"data/derived/grammar_secondary_pedagogy_v1.jsonl"
PROVENANCE={"MODEL_AUTHORED_PEDAGOGY_NOT_PRINTED","PROJECT_AUTHORED_PEDAGOGY_NOT_PRINTED"}


@lru_cache(maxsize=2)
def _index(mtime,size):
    rows=[json.loads(l) for l in INDEX.read_text(encoding="utf8").splitlines() if l.strip()]
    result={r["unit_id"]:r for r in rows}
    return result if len(result)==len(rows) and len(result)<=78 else {}


def verify_secondary_pedagogy(profile,reader=None):
    if not INDEX.is_file():return None
    reader=reader or READER
    grade,volume,unit=(int(profile[k]) for k in ("grade","volume","unit"))
    if not 6<=grade<=12:return None
    stat=INDEX.stat()
    record=_index(stat.st_mtime_ns,stat.st_size).get(f"gs-g{grade:02d}-v{volume}-u{unit:02d}")
    if not record or record.get("gold_approved") is not False or record.get("provenance") not in PROVENANCE:
        return None
    book=reader.registered_source(grade,volume)
    if (record["source_sha256"]!=book.source_sha256 or record["source_graph"]!=profile["source_graph"]
            or record["source_graph"]!="urn:alphamini:kb-v3:source:"+book.source_sha256
            or tuple(int(record[k]) for k in ("grade","volume","unit"))!=(grade,volume,unit)):
        return None
    owner=reader._unit_pages(book)
    blocks={(int(p["page_number"]),str(b["block_id"])):b
            for p in reader._dataset(book)["pages"] if owner.get(int(p["page_number"]))==unit
            for b in p.get("blocks",[]) if b.get("block_id")}
    objectives=record.get("learning_objectives")
    if not isinstance(objectives,list) or not 1<=len(objectives)<=10:return None
    from .source_grammar_structured_reader_v1 import get_unit_grammar
    baseline=get_unit_grammar(grade,volume,unit)
    topics={item["title_vi"] for item in baseline["grammar_items"]} if baseline else set()
    result=[]
    def good(value,n):return isinstance(value,str) and bool(value.strip()) and len(value)<=n and "\n" not in value
    for obj in objectives:
        if not good(obj.get("explanation_vi"),900) or not good(obj.get("usage_vi"),900):return None
        for field,n in (("formula_optional",600),("common_mistake_vi",900),("example_authored",900)):
            value=obj.get(field)
            if value is not None and not good(value,n):return None
        title=obj.get("topic_title") or obj.get("title_vi")
        if title is not None and (not good(title,400) or title not in topics):return None
        refs=obj.get("source_evidence")
        if not isinstance(refs,list) or not 1<=len(refs)<=16:return None
        proofs=[]
        for ref in refs:
            key=int(ref["pdf_page"]),str(ref["source_block"])
            block=blocks.get(key)
            if (not block or not isinstance(ref.get("source_text"),str) or not ref["source_text"].strip()
                    or block.get("normalized_text")!=ref["source_text"]
                    or block.get("provenance",{}).get("source_sha256")!=book.source_sha256
                    or ("source_sha256" in ref and ref["source_sha256"]!=book.source_sha256)):
                return None
            proofs.append({"graph":record["source_graph"],"page":str(key[0]),"block":key[1],
                           "label":ref["source_text"],"grade":str(grade),"volume":str(volume),
                           "unit_number":str(unit),"source_type":"verified_source_block","kind":block.get("content_type")})
        result.append(({**{k:v for k,v in obj.items() if k!="source_evidence"},"topic_title":title},proofs))
    return result


def render_secondary_pedagogy(profile,question_folded, *, topic_title=None, force_scope=False):
    if topic_title is None and not force_scope and not is_broad_grammar_question(question_folded):return [],[]
    try: result=verify_secondary_pedagogy(profile)
    except (OSError,ValueError,TypeError,KeyError):return [],[]
    if not result:return [],[]
    if topic_title is not None:
        result=[(obj,refs) for obj,refs in result if obj.get("topic_title")==topic_title]
        if not result:return [],[]
    lines=[]
    proofs={}
    for obj,refs in result:
        title=obj.get("topic_title")
        heading=f"  - **Luyện tập {title}:**" if title else "  - **Luyện tập vận dụng:**"
        lines.append(heading+" "+obj["usage_vi"])
        if obj.get("common_mistake_vi"):
            lines.append("    - **Lỗi thường gặp:** "+obj["common_mistake_vi"])
        if obj.get("example_authored"):
            lines.append("    - **Ví dụ tự đặt thêm:** "+obj["example_authored"])
        for row in refs:proofs[(row["page"],row["block"])]=row
    return lines,list(proofs.values())

