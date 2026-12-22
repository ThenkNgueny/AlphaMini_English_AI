"""Composed learner queries: each requested facet must have its own scope and proof."""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass

from .entity_linker import link_entities
from .source_glossary_v3 import normalize_headword

_TITLE = re.compile(r"(?:\btên\s+(?:là\s+)?gì\b|\btên\s+unit\b|\bnêu\s+tên\b)", re.I)
_MEAN = re.compile(r"\b(?:nghĩa|meaning)\b", re.I)
_IPA = re.compile(r"\b(?:ipa|phiên âm|phát âm)\b", re.I)
_WORD = r"[a-z](?:[a-z'-]{0,38}[a-z])?"
_QUOTED = r'["“‘' + "'" + r'](' + _WORD + r')["”’' + "'" + r']'


@dataclass(frozen=True)
class Request:
    kind: str
    grade: int
    volume: int | None
    units: tuple[int, ...]
    words: tuple[str, ...] = ()
    title: bool = False
    # Ordered (headword, needs_meaning, needs_ipa). Empty preserves the legacy request.
    facets: tuple[tuple[str, bool, bool], ...] = ()
    premise_volume: int | None = None


# Require a facet immediately bound to an explicit English headword.
# A bare "nghĩa ... IPA" cannot steal the existing paired-word/Unit routes.
_FACET_WORD = re.compile(
    r'\b(?P<facet>nghĩa(?: tiếng việt)?|meaning|ipa|phiên âm(?: ipa)?|cách đọc)\s+của\s+'
    r'(?:từ\s+)?[“"‘\']?(?P<term>'+_WORD+r')[”"’\']?(?![\w\-])'
    r'(?=\s*(?:[.,;?!]|$|\b(?:nhưng|trong|rồi|sau đó|ở|và (?:lấy|cho|ghi|nêu))\b))',
    re.I,
)
_NO_MEANING = re.compile(
    r'\b(?:đừng|không cần|không yêu cầu|không được)\s+(?:dịch|(?:ghi|cho|nêu)\s+nghĩa(?:\s+của)?)\s+'
    r'(?:từ\s+)?[“"‘\']?('+_WORD+r')[”"’\']?(?![\w\-])',re.I,
)
_UNIT_VOLUME_PREMISE = re.compile(
    r'\bunit\s+(\d{1,2})\s*(?:lớp\s+\d{1,2}\s*)?'
    r'(?:nằm\s+ở|nằm\s+trong|thuộc)\s+tập\s+([12])\b',re.I,
)
_CATALOG_PER_VOLUME = re.compile(r'\b(?:mỗi|từng)\s+tập\b',re.I)
_CATALOG_ACTION = re.compile(r'\b(?:bao nhiêu\s+unit|đếm\s+(?:số\s+)?unit|tính\s+tổng)\b',re.I)
_STRICT_VOLUME = re.compile(
    r'\b(?:chỉ\s+(?:dùng|lấy|tra|tìm|xem|sử dụng)|(?:đừng|không được)\s+tự\s+đổi\s+tập)\b',re.I,
)
_STRICT_WORD = re.compile(
    r'\b(?:nghĩa\s+và\s+(?:ipa|phiên âm(?: ipa)?)|(?:ipa|phiên âm(?: ipa)?)\s+và\s+nghĩa)\s+của\s+'
    r'(?:từ\s+)?[“"‘\']?('+_WORD+r')[”"’\']?(?![\w\-])',re.I,
)


def _ordered_facets(q):
    requested = {}
    for match in _FACET_WORD.finditer(q):
        term, facet = match["term"], match["facet"]
        meaning = facet.startswith(("nghĩa","meaning"))
        existing = requested.get(term,(False,False))
        requested[term] = existing[0] or meaning, existing[1] or not meaning
    # A normal one-word lookup belongs to the existing route.
    if not 2 <= len(requested) <= 8:
        return ()
    no_meaning = set(_NO_MEANING.findall(q))
    return tuple((term,meaning and term not in no_meaning,ipa)
                 for term,(meaning,ipa) in requested.items()
                 if (meaning and term not in no_meaning) or ipa)


def parse(question, grade=None, unit=None):
    ent = link_entities(question)
    if len(ent.grades) > 1 or len(ent.volumes) > 1 or ent.pages or ent.lessons:
        return None
    g = ent.grades[0] if ent.grades else grade
    if not g or (grade and g != grade):
        return None
    v = ent.volumes[0] if ent.volumes else None
    units = tuple(dict.fromkeys(ent.units)) or ((unit,) if unit else ())
    if not units or (unit and units != (unit,)):
        return None
    q = question.casefold()
    title = bool(_TITLE.search(q))
    if len(units) == 1 and title and re.search(r"\bcâu hỏi\b",q) and re.search(r"\bdịch\b",q):
        return Request("question",g,v,units,title=True)
    if len(units)==1 and ent.units and _CATALOG_ACTION.search(q) and _CATALOG_PER_VOLUME.search(q):
        premise = _UNIT_VOLUME_PREMISE.search(q)
        if (title or re.search(r"\btập\s+nào\b",q)) and (
                not v or (premise and int(premise[1])==units[0] and int(premise[2])==v)):
            # A premise is a claim to check, not the source filter for an all-volume count.
            return Request("catalog",g,None,units,title=True,premise_volume=v if premise else None)
    if len(units)==1:
        facets=_ordered_facets(q)
        if facets:
            return Request("words",g,v,units,tuple(x[0] for x in facets),facets=facets)
        if v and _STRICT_VOLUME.search(q):
            strict_term=_STRICT_WORD.search(q)
            if strict_term:
                return Request("words",g,v,units,strict_term.groups())
    if not (_MEAN.search(q) and (_IPA.search(q) or title)):
        return None
    quoted = re.findall(_QUOTED,q)
    if len(units)==2 and len(quoted)==1 and re.search(r"\b(?:khác nghĩa|so sánh)\b",q):
        return Request("words",g,v,units,tuple(quoted))
    if len(units)!=1:
        return None
    pair = re.search(r'(?<![a-z])["“]?(' + _WORD + r')["”]?\s+(?:và|and)\s+["“]?(' + _WORD + r')["”]?\s+(?:(?:trong|ở)\s+bài\s+)?(?:có\s+)?nghĩa\b',q)
    if not pair and _IPA.search(q):
        pair=re.search(r'\bcủa\s+["“]?(' + _WORD + r')["”]?\s+(?:và|and)\s+["“]?(' + _WORD + r')["”]?\s+trong\b',q)
    if pair:
        words = tuple(dict.fromkeys(pair.groups()))
        if len(words)==2:
            return Request("words",g,v,units,words)
    if title:
        single = re.search(r'\b(?:từ\s+|và\s+)["“]?(' + _WORD + r')["”]?\s+(?:(?:trong|ở)\s+bài\s+)?(?:có\s+)?nghĩa\b',q)
        if single:
            return Request("words",g,v,units,single.groups(),True)
    return None


def _books(req,reader,graph):
    for volume in (req.volume,) if req.volume else (1,2):
        try:
            source=reader.registered_source(req.grade,volume)
        except (ValueError,OSError,KeyError,LookupError):
            continue
        actual="urn:alphamini:kb-v3:source:"+source.source_sha256
        if not graph or actual==graph:
            yield source,actual


def _row(source,graph,unit,page,block,text,kind):
    return dict(grade=str(source.grade),volume=str(source.volume),unit_number=str(unit),
                graph=graph,page=str(page),block=block,label=text,kind=kind)


def _titles(req,reader,graph,all_units=False):
    for source,gph in _books(req,reader,graph):
        folder=reader.profiles_root/source.source_sha256
        physical={(page["page_number"],b["block_id"]):b.get("normalized_text","")
                  for page in reader._dataset(source).get("pages",[])
                  for b in page.get("blocks",[])}
        for f in sorted(folder.glob("unit-??.json") if all_units else
                        (folder/f"unit-{u:02d}.json" for u in req.units)):
            try:
                profile=json.loads(f.read_text("utf8"))
                u=profile["unit"]
                if (f.name!=f"unit-{u:02d}.json"
                        or (profile["source_graph"],profile["grade"],profile["volume"])!=(gph,source.grade,source.volume)):
                    continue
                title=profile["title"].strip()
                ev=[_row(source,gph,u,x["page"],x["block"],physical[x["page"],x["block"]],"unit_title")
                    for x in profile["topic"]["evidence"] if x["graph"]==gph]
                if title and ev and all(x["label"] for x in ev):
                    yield source,profile,ev
            except (OSError,ValueError,KeyError,TypeError):
                continue


def _translate_question(line):
    # Small literal translation patterns. Do not present AI paraphrase as a quote.
    if re.fullmatch(r"Who can you see in the (?:pictures|picture)\?",line,re.I):
        return "Bạn có thể nhìn thấy ai trong "+("các bức tranh?" if "pictures" in line.lower() else "bức tranh?")
    if re.fullmatch(r"What are they doing\?",line,re.I):
        return "Họ đang làm gì?"
    return None


def _volume_scope_message(req,reader,graph):
    """Check Unit membership before retrieval; never substitute other-volume vocabulary."""
    if req.volume is None:
        return None
    from dataclasses import replace
    if not list(_books(req,reader,graph)) or list(_titles(req,reader,None)):
        return None
    # No off-volume facts/page IDs are returned. Check only catalog presence
    # independently before asserting wrong volume rather than missing data.
    alternatives=list(_titles(replace(req,volume=None),reader,None))
    if any(source.volume!=req.volume for source,_,_ in alternatives):
        return (f"Unit {req.units[0]} không nằm trong lớp {req.grade} tập {req.volume}. "
                "Mình không tra sang tập khác. Em muốn đổi tập không?")
    return None


def answer(req,reader,graph=None):
    from .source_scoped_learning_v1 import collect,LearningRequest
    rows=[]
    lines=[]
    if len(req.units)==1 and req.kind in {"words","question"}:
        mismatch=_volume_scope_message(req,reader,graph)
        if mismatch:
            return mismatch, [], "unit_outside_requested_volume"
    if req.kind in {"question","catalog"} or req.title:
        titles=list(_titles(req,reader,graph,req.kind=="catalog"))
        selected=[(book,pr,ev) for book,pr,ev in titles if pr["unit"] in req.units]
        if len(selected)!=1:
            return "Chưa xác minh được Unit trong đúng phạm vi sách đã chọn.", [], "unit_not_verified"
        source,profile,title_rows=selected[0]
        if req.kind=="catalog":
            from src.ingestion.grade_collections import ALL_VOLUMES
            if {book.volume for book,_,_ in titles} != set(ALL_VOLUMES[req.grade]):
                return "Chưa xác minh được đầy đủ các tập để đếm tổng số Unit.", [], "incomplete_volume_scope"
            counts=Counter(book.volume for book,_,_ in titles)
            number=sum(counts.values())
            breakdown=", ".join(f"tập {v}: {n} Unit" for v,n in sorted(counts.items()))
            if req.premise_volume and req.premise_volume!=source.volume:
                lines.append(f"Đính chính: Unit {profile['unit']} thuộc tập {source.volume}, không phải tập {req.premise_volume}.")
            lines.append(f"**Lớp {req.grade} có {number} Unit** ({breakdown}), không tính Review.")
            rows.extend(row for _,_,ev in titles for row in ev)
        else:
            rows.extend(title_rows)
        title=profile["title"]
        if title.isupper():
            title=title.title()
        lines.append(f"**Unit {profile['unit']} – {title}** (lớp {source.grade}, tập {source.volume}, trang PDF {title_rows[0]['page']}).")
        if req.kind=="question":
            from .source_sentence_quality_v3 import is_complete_english_sentence
            start,end=profile["pdf_pages"]["start"],profile["pdf_pages"]["exclusive_end"]
            for page in reader._dataset(source)["pages"]:
                if not start<=page["page_number"]<end:
                    continue
                for block in page["blocks"]:
                    text=re.sub(r"^\s*\d{1,2}[.)]\s*","",block.get("normalized_text","").strip())
                    vi=_translate_question(text)
                    if vi and is_complete_english_sentence(text):
                        n=page["page_number"]
                        rows.append(_row(source,profile["source_graph"],profile["unit"],n,
                                         block["block_id"],text,"source_question"))
                        lines.extend((f"**Câu hỏi trong sách (trang PDF {n}):** {text}", f"**Bản dịch tiếng Việt (diễn giải):** {vi}"))
                        return "\n".join(lines),rows,None
            return "\n".join(lines+["Chưa xác minh được câu hỏi kèm bản dịch trong Unit này."]),rows,"question_translation_unverified"
    if req.kind!="words":
        return "\n".join(lines),rows,None
    missing=False
    for unit in req.units:
        found,_=collect(LearningRequest("vocab",req.grade,req.volume,unit,True,True),
                        reader,selected_graph=graph)
        for word,wants_meaning,wants_ipa in (req.facets or tuple((term,True,True) for term in req.words)):
            entries=[r for r in found if normalize_headword(r.get("word",""))==normalize_headword(word)]
            if not entries:
                missing=True
                lines.append(f"- **{word} · Unit {unit}:** Chưa xác minh được trong bảng từ vựng của Unit này.")
            for row in entries:
                def verified(field,status):
                    val=row.get(field)
                    flag=row.get(status,"")
                    return val if val and not any(x in flag for x in ("unchecked","missing","unverified","ai_suggested","ai_draft","printed_wordlist_ocr")) else None
                meaning=verified("meaning","meaning_status") if wants_meaning else None
                ipa=verified("pronunciation","pronunciation_status") if wants_ipa else None
                missing |= (wants_meaning and not meaning) or (wants_ipa and not ipa)
                src=row.get("glossary_source") or ("trang PDF "+row["page"])
                refer=" (tham khảo)" if "reference" in row.get("pronunciation_status","") else ""
                requested_parts=[]
                if wants_meaning:
                    requested_parts.append(meaning or "chưa xác minh nghĩa")
                if wants_ipa:
                    requested_parts.append(f"IPA {ipa or 'chưa xác minh'}{refer}")
                rendered=" · ".join(requested_parts)
                lines.append(f"- **{word} · Unit {unit}:** {rendered}. "
                             f"Nguồn: lớp {row['grade']}, tập {row['volume']}, {src}.")
                anchors=row.get("_anchors") or []
                out={k:v for k,v in row.items() if k!="_anchors"}
                if not wants_meaning:
                    for key in ("meaning","meaning_status","meaning_vi","gloss","glossary_meaning","glossary_blocks"):
                        out.pop(key,None)
                if not wants_ipa:
                    for key in ("pronunciation","pronunciation_status","ipa"):
                        out.pop(key,None)
                rows.append(dict(out,unit_number=str(unit)))
                gp=re.fullmatch(r"trang PDF (\d+)",str(src))
                for n,bid,label in dict.fromkeys(anchors):
                    if gp and n==int(gp[1]) and (str(n),bid)!=(row["page"],row["block"]) and bid in out.get("glossary_blocks",[]):
                        rows.append(dict(out,unit_number=str(unit),page=str(n),block=bid,label=label,kind="wordlist_proof"))
    return "\n".join(lines),rows,"partial_lexical_evidence" if missing else None
