"""Composable, data-driven grammar families with explicit physical source scopes."""
from __future__ import annotations
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import unicodedata
from src.rag.kb_adapter import KBDataReader

ROOT=Path(__file__).resolve().parents[2]
INDEX=ROOT/"data/derived/grammar_composed_teaching_v1.jsonl"
READER=KBDataReader()


def fold(value):
    text=unicodedata.normalize("NFD",str(value).casefold().replace("đ","d"))
    return " ".join(re.sub(r"[^a-z0-9]+"," ","".join(c for c in text if unicodedata.category(c)!="Mn")).split())


@lru_cache(maxsize=2)
def _index(mtime, size):
    rows=[json.loads(l) for l in INDEX.read_text(encoding="utf8").splitlines() if l.strip()]
    return {r["family_slug"]:r for r in rows if r.get("provenance")=="MODEL_AUTHORED_PEDAGOGY_NOT_PRINTED" and r.get("gold_approved") is False}


def bank():
    if not INDEX.is_file():return {}
    stat=INDEX.stat()
    return _index(stat.st_mtime_ns,stat.st_size)


def match(question):
    q=fold(question)
    for family in bank().values():
        explicitly=[]
        for kind, aliases in family["aliases"].items():
            if kind=="general":continue
            if any(re.search(r"\b"+re.escape(fold(a))+r"\b",q) for a in aliases):
                explicitly.append(kind)
        if explicitly:
            return family,explicitly
        if any(re.search(r"\b"+re.escape(fold(a))+r"\b",q) for a in family["aliases"].get("general",[])):
            if re.search(r"\b(?:orders?|requests?|offers?|advice|menh lenh|yeu cau|de nghi|loi khuyen)\b",q):
                continue
            return family,[k for k in family["aliases"] if k!="general"]
    return None


def matched_slugs(question):
    result=match(question)
    if not result:return []
    row,kinds=result
    return [row["family_slug"]+"_"+kind for kind in kinds]


def _verified_scope(scope, reader):
    g,v=int(scope["grade"]),int(scope["volume"])
    src=reader.registered_source(g,v)
    graph="urn:alphamini:kb-v3:source:"+src.source_sha256
    if graph!=scope["source_graph"] or src.source_sha256!=scope["source_sha256"]:return None
    if scope.get("review_status")!="AI_VISUAL_PDF_SOURCE_REVIEW_NOT_GOLD":return None
    page_owner=reader._unit_pages(src)
    actual={(int(p["page_number"]),b["block_id"]):b for p in reader._dataset(src)["pages"] for b in p.get("blocks",()) if b.get("block_id")}
    results=[]
    for ref in scope["refs"]:
        page=int(ref["pdf_page"]);unit=int(ref["unit"])
        key=page,ref["source_block"];block=actual.get(key)
        if (not block or page_owner.get(page)!=unit or unit not in scope["units"]
                or block.get("normalized_text")!=ref["source_text"]
                or block.get("provenance",{}).get("source_sha256")!=src.source_sha256
                or hashlib.sha256(ref["source_text"].encode()).hexdigest()!=ref["source_text_sha256"]):
            return None
        results.append({"graph":graph,"page":str(page),"block":key[1],"label":ref["source_text"],
                        "kind":block.get("content_type"),"source_type":"verified_source_block",
                        "grade":str(g),"volume":str(v),"unit_number":str(unit)})
    return results or None


def _positive(q, regex):
    return any(not re.search(r"\b(?:do not|don t|without|no|khong|dung)\b[^.!?]{0,32}$",q[max(0,m.start()-40):m.start()]) for m in re.finditer(regex,q))


def _example_count(q, present):
    if re.search(r"\b(?:no|without|do not|don t|khong|dung)\s+(?:(?:give|provide|include|show|cho|dua|them)\s+)?(?:any\s+)?(?:examples?|vi du)\b",q):return 0
    if not _positive(q,r"\b(?:examples?|vi du|pairs?|cap)\b"): return min(2,present)
    m=re.search(r"\b(\d+|one|two|three|four|five|mot|hai|ba|bon|nam)\s+(?:pairs?|cap|examples?|vi du)\b",q)
    if not m:return min(3,present)
    value={"one":1,"two":2,"three":3,"four":4,"five":5,"mot":1,"hai":2,"ba":3,"bon":4,"nam":5}.get(m[1])
    return min(present,value if value is not None else int(m[1]))


def lookup(question, *, grade=None, unit=None, volume=None, graph=None, reader=None):
    found=match(question)
    if not found:return None
    family,required=found
    q=fold(question)
    reader=reader or READER
    candidates=[]
    for s in family["sources"]:
        if grade is not None and int(s["grade"])!=int(grade):continue
        if volume is not None and int(s["volume"])!=int(volume):continue
        if graph and s["source_graph"]!=graph:continue
        if unit is not None and s["units"]!=[int(unit)]:continue
        if not set(required)<=set(s["coverage"]):continue
        candidates.append(s)
    # Prefer the smallest coherent source scope and then its documented rank.
    candidates.sort(key=lambda r:(len(r["units"]),int(r["priority"])))
    for scope in candidates:
        try: proofs=_verified_scope(scope,reader)
        except (OSError,ValueError,KeyError,TypeError):continue
        if not proofs:continue
        vi=bool(re.search(r"[\u00c0-\u1ef9\u0110\u0111]",question) or re.search(r"\b(?:giai thich|lop|cau tuong thuat|cau hoi)\b",q))
        lang="vi" if vi else "en"
        title=("**Câu kể và câu hỏi tường thuật**" if vi else "**Reported statements and reported questions**") if len(required)>1 else ("**Ngữ pháp: câu tường thuật**" if vi else "**Reported speech**")
        lines=[title]
        for section in family["sections"]:
            if section["id"] in {"statements","questions"} and section["id"] not in required:continue
            lines.extend([f"**{section[lang+'_title']}:**",section[lang]])
        pairs=[p for p in family["pairs"] if p["kind"] in required]
        translation=_positive(q,r"\b(?:vietnamese translations?|translate|dich|nghia tieng viet)\b")
        reason=_positive(q,r"\b(?:explain why|why each|reason(?:s)?|giai thich vi sao|tai sao|ly do)\b")
        count=_example_count(q,len(pairs))
        if count:
            lines.append("**Ví dụ tự đặt (không trích sách):**" if vi else "**Original practice examples (not textbook quotes):**")
            for i,p in enumerate(pairs[:count],1):
                lines.extend([f"{i}. **{p[lang+'_title']}**",
                    "Trực tiếp: "+p["direct"] if vi else "Direct: "+p["direct"],
                    "Tường thuật: "+p["reported"] if vi else "Reported: "+p["reported"]])
                if translation or vi:
                    lines.append("**Dịch tiếng Việt:** "+p["direct_vi"]+" / "+p["reported_vi"])
                if reason:
                    lines.append(("**Vì sao:** " if vi else "**Why:** ")+p["why_"+lang])
        cited=[]
        for u in scope["units"]:
            page_numbers=sorted({int(r["page"]) for r in proofs if int(r["unit_number"])==u})
            for page in page_numbers:
                printed=scope["printed_pages"].get(str(page))
                cited.append((f"Global Success lớp {scope['grade']}, Unit {u}, PDF trang {page} (trang in {printed})" if vi
                              else f"Global Success Grade {scope['grade']}, Unit {u}, PDF page {page} (printed page {printed})"))
        lines.append(("**Nguồn sách:** " if vi else "**Textbook sources:** ")+"; ".join(cited)+".")
        lines.append(scope["notes_"+lang])
        return {"answer":"\n".join(lines),"proofs":proofs,
                "grade":int(scope["grade"]),"unit":int(scope["main_unit"]),"units":scope["units"],
                "volume":int(scope["volume"]),"graph":scope["source_graph"],"slug":family["family_slug"]}
    return None


def exercise(slug,index):
    family=bank().get(slug)
    if not family:return None
    values=family.get("exercises",[])
    if not isinstance(index,int) or not 0<=index<len(values):return None
    value=values[index]
    if value["blank"].count("___")!=1 or not value.get("answer") or not value.get("base"):return None
    return value


def exercise_allowed(slug,index,refs):
    value=exercise(slug,index)
    if not value:return True
    kind=value.get("kind")
    if not kind:return True
    family=bank().get(slug)
    labels={fold(str(r.get("label",""))) for r in refs}
    # Specific source headings delimit a selected subtopic, whereas a generic
    # reported-speech page contains both kinds. This is not an ID/Unit override.
    observed=[]
    for section,aliases in family["aliases"].items():
        if section=="general":continue
        if any(fold(a) in labels for a in aliases):observed.append(section)
    return not observed or kind in observed


def exercise_prompt(slug,index,lang,blank,base):
    value=exercise(slug,index)
    if not value:return None
    return (("Chuyển câu trực tiếp sau sang câu tường thuật; điền phần còn thiếu: " if lang=="vi"
             else "Change this direct speech into reported speech; fill in the blank: ")+base+"\n"+blank)

