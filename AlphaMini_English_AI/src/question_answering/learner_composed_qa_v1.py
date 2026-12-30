"""Composed learner queries: each requested facet must have its own scope and proof."""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass

from .entity_linker import link_entities
from .source_glossary_v3 import normalize_headword

_TITLE = re.compile(r"(?:\btên\s+(?:là\s+)?gì\b|\btên\s+unit\b|\bnêu\s+tên\b)", re.I)
_MEAN = re.compile(r"\b(?:nghĩa|meanings?)\b", re.I)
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
    translation: bool = True
    grammar: bool = False
    unsupported: tuple[str, ...] = ()
    usage_words: tuple[str, ...] = ()
    generated_examples: bool = False
    contextual_allowed: bool = False
    vocab_count: int | None = None
    pattern_count: int | None = None


# Parse bounded grammatical groups, not template sentences. A facet applies
# only to its explicit headword or coordinated list, never to the whole Unit.
_MEAN_FACET=r"(?:nghĩa(?:\s+tiếng\s+việt)?|(?:vietnamese\s+)?meaning|cách\s+dịch|bản\s+dịch|translation)"
_IPA_FACET=r"(?:ipa|phiên\s+âm(?:\s+ipa)?|phát\s+âm|cách\s+đọc|pronunciation)"
_FACET=rf"(?:{_MEAN_FACET}|{_IPA_FACET})"
_WORD_VALUE=rf"""(?:["“'‘]([a-z][a-z' -]{{0,48}})["”'’]|({_WORD}))(?![\w'-])"""
_WORD_LIST_START=re.compile(rf"(?:từ\s+)?{_WORD_VALUE}",re.I)
_WORD_LIST_NEXT=re.compile(rf"\s*(?:,\s*(?:(?:và|and)\s+)?|\s+(?:và|and)\s+)(?:từ\s+)?{_WORD_VALUE}",re.I)
_FACET_WORD=re.compile(rf"\b(?P<field>{_FACET}(?:\s+(?:và|and)\s+{_FACET})?)\s+(?:của|of)\s+",re.I)
_REVERSE=re.compile(
    rf"\b(?:từ\s+)?{_WORD_VALUE}\s+(?P<field>(?:đọc|phát âm|dịch)\s+(?:sao|thế nào|ra sao)|(?:có\s+)?nghĩa\s+(?:là\s+)?gì)\b",
    re.I)
_NEGATIVE_FIELD=re.compile(
    rf"\b(?:đừng|không(?:\s+(?:cần|yêu\s+cầu|được))?|bỏ\s+qua|no|without|do\s+not|don't|don’t|never)\s+"
    rf"(?:(?:ghi|cho|nêu|thêm|trả|give|include|provide|show|add|tell)\s+)?(?:any\s+|the\s+)?(?P<field>dịch(?:\s+nghĩa)?|{_FACET})(?:\s+(?:của|of))?",
    re.I)
_FIELD_GAP=re.compile(r"^(?:này|đó|ra|sang|cho|của|riêng|cả|em|tôi|mình|theo|ghi|nêu|trả|and|then|also|please|show|tell|pdf|ipa|unit|for|of|the|to|is|only|just|no|not|any|each|every|both|these|those|them|it|that|this|vietnamese|english)$",re.I)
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


def _word_group(q, start):
    first=_WORD_LIST_START.match(q,start)
    if not first:
        return ()
    terms=[]
    def word(match):
        return " ".join((match[1] or match[2]).casefold().split())
    term=word(first)
    if first[1] is None and _FIELD_GAP.fullmatch(term):
        return ()
    terms.append(term)
    pos=first.end()
    while len(terms)<9 and (match:=_WORD_LIST_NEXT.match(q,pos)):
        term=word(match)
        if (match[1] is None and _FIELD_GAP.fullmatch(term)) or re.match(r"\s+(?:of|của)\b",q[match.end():],re.I):
            break
        terms.append(term)
        pos=match.end()
    return tuple(terms)


def _ordered_facets(q):
    requested = {}
    positive=[]
    negatives=[]
    for match in _NEGATIVE_FIELD.finditer(q):
        field=match["field"]
        start=match.end()
        clause=q[start:]
        terms=_word_group(q,start+len(clause)-len(clause.lstrip()))
        kinds=(field.startswith("dịch") or bool(re.search(_MEAN_FACET,field,re.I)),
               bool(re.search(_IPA_FACET,field,re.I)))
        negatives.append((match.start(),match.end(),terms,kinds))
    for match in _FACET_WORD.finditer(q):
        if any(lo<=match.start()<hi for lo,hi,_,_ in negatives):
            continue
        field=match["field"]
        terms=_word_group(q,match.end())
        if terms:
            positive.append((match.start(),terms,bool(re.search(_MEAN_FACET,field,re.I)),
                             bool(re.search(_IPA_FACET,field,re.I))))
    for match in _REVERSE.finditer(q):
        field=match["field"]
        term=match[1] or match[2]
        if _FIELD_GAP.fullmatch(term):continue
        meaning=field.startswith(("dịch","nghĩa","có nghĩa"))
        positive.append((match.start(),(term,),meaning,not meaning))
    for _,terms,meaning,ipa in sorted(positive):
        for term in terms:
            before=requested.get(term,(False,False))
            requested[term]=before[0] or meaning,before[1] or ipa
    # Leave ordinary simple single-word queries to the prior route unless an
    # explicit field exclusion requires joint policy enforcement.
    if not requested or (len(requested)==1 and not negatives):
        return (),False
    overflow=len(requested)>8
    for _,_,terms,(meaning,ipa) in negatives:
        for term in terms or tuple(requested):
            if term in requested:
                before=requested[term]
                requested[term]=before[0] and not meaning,before[1] and not ipa
    filtered=tuple((w,m,i) for w,(m,i) in list(requested.items())[:8] if m or i)
    return filtered, "limit" if overflow else "excluded" if not filtered else None


def parse(question, grade=None, unit=None):
    ent = link_entities(question)
    if len(ent.grades) > 1 or len(ent.volumes) > 1 or ent.pages or ent.lessons:
        return None
    g = ent.grades[0] if ent.grades else grade
    if grade and g != grade:
        return None
    v = ent.volumes[0] if ent.volumes else None
    units = tuple(dict.fromkeys(ent.units)) or ((unit,) if unit else ())
    if unit and units != (unit,):
        return None
    q = question.casefold()
    if not g:
        # Only exact coordinated headwords are eligible without a grade.
        facets,issue=_ordered_facets(q)
        if not units and len(facets)>1 and not issue:
            return Request("words",None,v,(),tuple(w for w,_,_ in facets),facets=facets)
        # A named single facet with an explicit target language is not a
        # broad glossary dump. Preserve an exact source row for a follow-up.
        if not units and re.search(r"\b(?:vietnamese meaning|nghĩa tiếng việt|ipa|pronunciation)\b",q):
            from .lexical_intent_v3 import parse_lexical_question
            named=parse_lexical_question(question)
            if named and named.intent in {"GET_WORD_MEANING","GET_WORD_PRONUNCIATION"} and re.fullmatch(r"[a-z][a-z'-]{0,39}",named.term or "",re.I) and not _FIELD_GAP.fullmatch(named.term) and named.term.casefold() not in {"what","its","their","word"}:
                return Request("words",None,v,(),(named.term,),facets=((named.term,named.intent=="GET_WORD_MEANING",named.intent=="GET_WORD_PRONUNCIATION"),))
        return None
    if len(units)==1:
        from .semantic_facets_v3 import fold
        normalized=fold(question)
        number=r"(\d{1,2}|one|two|three|four|five|mot|hai|ba|bon|nam)"
        values={"one":1,"two":2,"three":3,"four":4,"five":5,"mot":1,"hai":2,"ba":3,"bon":4,"nam":5}
        vocab=re.search(r"\b"+number+r"\s+(?:tu vung|vocabulary(?: words| items)?|words?)\b",normalized)
        patterns=re.search(r"\b"+number+r"\s+(?:mau cau|cau mau|sentence patterns?|sample sentences?)\b",normalized)
        if patterns and not vocab and re.search(r"\b(?:explain|giai thich|phan tich)\b",normalized):
            num=int(patterns[1]) if patterns[1].isdigit() else values[patterns[1]]
            if 1<=num<=10:return Request("pattern_explanation",g,v,units,pattern_count=num)
        if vocab and patterns and not re.search(r"\b(?:khong|dung|no|without)\s+(?:lay|cho|include|give)?\s*(?:tu vung|vocabulary|mau cau|sentence pattern)\b",normalized):
            def num(m):return int(m[1]) if m[1].isdigit() else values[m[1]]
            if 1<=num(vocab)<=20 and 1<=num(patterns)<=10:
                return Request("unit_bundle",g,v,units,vocab_count=num(vocab),pattern_count=num(patterns))
        if (re.search(r"\b(?:title|name of unit|ten unit|tieu de)\b",normalized)
                and re.search(r"\b(?:grammar|sentence pattern|ngu phap|mau cau)\b",normalized)
                and re.search(r"\b(?:one|1|mot)\s+(?:practice question|cau luyen tap|cau hoi luyen tap)\b",normalized)
                and re.search(r"\b(?:without (?:giving |showing )?(?:the )?answer|no answer|do not (?:give|show) (?:the )?answer|khong (?:cho|dua|hien) dap an|chua (?:cho|dua) dap an)\b",normalized)):
            return Request("unit_quiz",g,v,units,title=True)
    # Explicit per-word usage + examples are orthogonal to meaning/IPA.
    usage=tuple(dict.fromkeys(w for m in re.finditer(r"\b(?:cách dùng|usage|how to use)\s+(?:(?:của|of)\s+)?",q) for w in _word_group(q,m.end())))
    generated=bool(re.search(r"\b(?:mỗi từ|từng từ|each word|for each word)\b",q) and re.search(r"\b(?:ví dụ|example|examples|câu mẫu)\b",q))
    # Authored sentence requests often use the already-mentioned headwords
    # as the referent ("write a sentence for each"). No need for the word
    # "example" or the redundant suffix "each word". Keep exact source
    # examples outside this route and leave explicit negative clauses alone.
    for clause in re.split(r"[.!?;]",q):
        if re.search(r"\b(?:don't|do not|never|không(?: cần)?|đừng)\s+(?:make|write|create|compose|generate|đặt|viết|tạo)\b",clause):
            continue
        authored_en=re.search(r"\b(?:make|write|create|compose|generate)\s+(?:an?\s+|one\s+|two\s+|\d+\s+)?(?:english\s+)?(?:sentences?|examples?)\s+(?:for\s+)?each(?:\s+(?:word|term))?\b",clause)
        authored_vi=re.search(r"\b(?:đặt|viết|tạo)\s+(?:một\s+|hai\s+|\d+\s+)?(?:câu(?:\s+tiếng\s+anh)?|ví\s+dụ)\s+(?:cho\s+)?(?:mỗi|từng)\s+từ\b",clause)
        if authored_en or authored_vi:generated=True;break
    if (not units or len(units)==1) and (usage or generated):
        facets,issue=_ordered_facets(q)
        wanted=dict((w,(m,i)) for w,m,i in facets)
        for w in usage: wanted.setdefault(w,(False,False))
        if len(wanted)>=2 or (usage and wanted):
            return Request("words",g,v,units,tuple(wanted),facets=tuple((w,*f) for w,f in wanted.items()),usage_words=usage,generated_examples=generated)
    if not units:
        facets,issue=_ordered_facets(q)
        if facets:
            return Request("words",g,v,units,tuple(w for w,_,_ in facets),facets=facets)
        return None
    title = bool(_TITLE.search(q))
    if len(units) == 1 and title and re.search(r"\bcâu hỏi\b",q):
        from .learner_example_dialogue_v1 import requested_question_facets
        translation,grammar=requested_question_facets(q)
        if translation or grammar or re.search(r"\b(?:trích|lấy|cho|tìm)\b.{0,35}\bcâu hỏi\b",q):
            return Request("question",g,v,units,title=True,translation=translation,grammar=grammar)
    if len(units)==1 and ent.units and _CATALOG_ACTION.search(q) and _CATALOG_PER_VOLUME.search(q):
        premise = _UNIT_VOLUME_PREMISE.search(q)
        if (title or re.search(r"\btập\s+nào\b",q)) and (
                not v or (premise and int(premise[1])==units[0] and int(premise[2])==v)):
            # A premise is a claim to check, not the source filter for an all-volume count.
            return Request("catalog",g,None,units,title=True,premise_volume=v if premise else None)
    if len(units)==1:
        facets,facet_issue=_ordered_facets(q)
        if facets or facet_issue:
            unsupported=[]
            if facet_issue=="limit":
                unsupported.append("Chỉ xử lý tối đa 8 từ đầu trong một lượt.")
            extra = re.search(r"\b(?:giải thích|phân tích)\s+(?:thêm\s+)?(?:ngữ pháp|cấu trúc)\b",q)
            if extra:
                unsupported.append("Chưa có giải thích ngữ pháp đã kiểm tra cho phần yêu cầu này.")
            examples=re.search(r"\b(?:trích|lấy|cho|tìm)\b.{0,28}\b(?:ví dụ|câu mẫu|cách dùng)\b",q)
            if examples and not re.search(r"\b(?:ví dụ tự đặt|tự đặt|tự viết)\b",q):
                unsupported.append("Chưa đối chiếu được ví dụ từ sách cho từng mục trong lượt này.")
            if not facets:
                unsupported.append("Không còn mục từ vựng nào được yêu cầu sau khi áp dụng các phần bạn muốn bỏ.")
            return Request("words",g,v,units,tuple(x[0] for x in facets),title=title,
                           facets=facets,unsupported=tuple(unsupported))
        if v and _STRICT_VOLUME.search(q):
            strict_term=_STRICT_WORD.search(q)
            if strict_term:
                return Request("words",g,v,units,strict_term.groups())
    if len(units)==1 and ent.units:
        # "Dịch sang tiếng Việt" after a request to quote a source question
        # is a translation of that sentence, never a lookup of the word "sang".
        from .learner_example_dialogue_v1 import parse_source_question
        if parse_source_question(question,g,units[0]) is not None:
            return None
        from .lexical_intent_v3 import parse_lexical_question
        lexical=parse_lexical_question(question)
        if lexical and lexical.intent in {"GET_WORD_PRONUNCIATION","GET_WORD_MEANING","GET_WORD_DETAILS"} and lexical.term:
            meaning=lexical.intent!="GET_WORD_PRONUNCIATION"
            ipa=lexical.intent!="GET_WORD_MEANING"
            contextual=meaning and not re.search(r"\b(?:wordlist|bảng từ vựng|danh sách từ vựng|từ vựng trong sách)\b",q)
            return Request("words",g,v,units,(lexical.term,),facets=((lexical.term,meaning,ipa),),contextual_allowed=contextual)
    if len(units)==1 and v and re.search(r"\b(?:is in volume|belongs to volume|is in vol)\s*[12]\s*,?\s*(?:right|correct|isn.t it)\b",q) and re.search(r"\b(?:title|name)\b",q) and re.search(r"\b(?:vocabulary|tu vung|từ vựng)\b",q):
        n=re.search(r"\b(one|two|three|four|five|\d+)\s+sentence patterns?\b",q)
        if n:
            num={"one":1,"two":2,"three":3,"four":4,"five":5}.get(n[1],int(n[1]) if n[1].isdigit() else 2)
            if 1<=num<=5:return Request("unit_bundle",g,None,units,title=True,premise_volume=v,vocab_count=None,pattern_count=num)
    if not (_MEAN.search(q) and (_IPA.search(q) or title)):
        return None
    quoted = re.findall(_QUOTED,q)
    if len(units)==2 and len(quoted)==1 and re.search(r"\b(?:khác nghĩa|so sánh|compare|contrast)\b",q):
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


def answer(req,reader,graph=None,*,grounded_rows=None):
    from .source_scoped_learning_v1 import collect,LearningRequest
    rows=[]
    lines=[]
    if req.kind=="pattern_explanation":
        from .source_unit_comparison_v1 import _physical_examples,_representative_patterns
        from .learner_example_dialogue_v1 import explain_question_grammar
        actual=list(_titles(req,reader,graph))
        if len(actual)!=1:return "Chưa xác minh được bài học.",[],"unit_title_unverified"
        source,profile,_=actual[0];gph=profile["source_graph"];unit=req.units[0]
        pool=_physical_examples(profile,dict(graph=gph,grade=req.grade,volume=source.volume,unit_number=unit,unit_title=profile["title"]),reader)
        ordered=_representative_patterns(pool,limit=req.pattern_count)
        for x in pool:
            if len(ordered)>=req.pattern_count:break
            if x not in ordered and x.get("block_kind") in ("structured_pattern","sentence_pattern","grammar","printed_grammar_example") and x["text"].endswith("?"):
                ordered.append(x)
        for i,x in enumerate(ordered,1):
            e=x["evidence"][0];sentence=x["text"];explanation=explain_question_grammar(sentence)
            lines.append(f"{i}. **{sentence}** (PDF trang {e['page']})\n   {explanation or 'Mẫu giao tiếp trong bài; chưa có giải thích chi tiết đã kiểm tra.'}")
            rows.append(_row(source,gph,unit,e["page"],e["block"],sentence,"sentence_pattern"))
        return "\n".join(lines),rows,None if len(ordered)==req.pattern_count else "partial_lexical_evidence"
    if req.kind=="unit_bundle":
        if req.premise_volume:
            actual=list(_titles(req,reader,graph))
            if len(actual)!=1:return "Chưa xác minh được tập sách của Unit này.",[],"unit_title_unverified"
            source,profile,anchors=actual[0]
            if source.volume!=req.premise_volume:
                lines.append(f"Unit {req.units[0]} thuộc tập {source.volume}, không phải tập {req.premise_volume}.")
            lines.append(f"**Unit {req.units[0]} – {profile['title']}** (lớp {req.grade}, tập {source.volume})")
            rows.extend(anchors)
            from dataclasses import replace
            req=replace(req,volume=source.volume)
        from .source_scoped_learning_v1 import render
        from src.web.chat_locked_sentence_patterns import locked_sentence_patterns
        from src.rag.kb_adapter import validate_rag_citations
        unit=req.units[0]
        learn=LearningRequest("vocab",req.grade,req.volume,unit,True,False,req.vocab_count)
        vocab,err=collect(learn,reader,selected_graph=graph)
        vocab=vocab[:req.vocab_count] if req.vocab_count is not None else vocab
        if vocab:
            lines.append(render(learn,vocab))
            for r in vocab:
                row={k:v for k,v in r.items() if k!="_anchors"}
                row.pop("pronunciation",None);row.pop("pronunciation_status",None);row.pop("ipa",None)
                rows.append(dict(row,unit_number=str(unit),source_blocks=[r["block"]]))
                if grounded_rows is not None:grounded_rows.append(dict(r,unit_number=str(unit)))
        else:lines.append("Mình chưa xác minh được từ vựng trong phạm vi này.")
        patterns=locked_sentence_patterns(f"{req.pattern_count} mẫu câu Unit {unit} lớp {req.grade}",
                    reader=reader,grade=req.grade,unit=unit,volume=req.volume,graph=graph)
        try:
            sources=patterns.sources if patterns and patterns.status=="answered" else []
            validate_rag_citations(sources,reader=reader)
        except (ValueError,KeyError,TypeError,OSError):sources=[]
        if sources:
            lines.append(patterns.answer.replace(f" (có nguồn cho {len(sources)}/{req.pattern_count} mẫu)",""))
            for p in sources:
                if len(p["source_block_ids"])!=1:continue
                book=reader.registered_source(int(p["grade"]),int(p["volume"]))
                rows.append(_row(book,p["source_graph"],unit,p["pdf_page"],p["source_block_ids"][0],p["excerpt"],"sentence_pattern"))
        else:lines.append("Mình chưa xác minh được mẫu câu từ sách trong phạm vi này.")
        # Fill absent physical pattern slots from the verified structured
        # communication pattern index, still requiring same page/Unit/graph.
        if len(sources)<req.pattern_count:
            from .source_unit_comparison_v1 import _physical_examples
            for src,prof,_ in _titles(req,reader,graph):
                pool=_physical_examples(prof,dict(graph=prof["source_graph"],grade=req.grade,volume=src.volume,unit_number=unit,unit_title=prof["title"]),reader)
                already={str(x.get("excerpt") or "").casefold() for x in sources}
                for x in pool:
                    if len(sources)>=req.pattern_count:break
                    if x.get("block_kind")!="structured_pattern" or not x["text"].endswith("?") or x["text"].casefold() in already:continue
                    e=x["evidence"][0];lines.append(f"**Mẫu giao tiếp bổ sung từ sách:** {x['text']} (PDF trang {e['page']})")
                    rows.append(_row(src,prof["source_graph"],unit,e["page"],e["block"],x["text"],"sentence_pattern"))
                    sources.append({"excerpt":x["text"]});already.add(x["text"].casefold())
        complete=(req.vocab_count is None or len(vocab)==req.vocab_count) and len(sources)==req.pattern_count
        return "\n\n".join(lines),rows,None if complete else "partial_lexical_evidence"
    if len(req.units)==1 and req.kind in {"words","question","unit_quiz"}:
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
        if req.kind=="unit_quiz":
            physical={(int(pg["page_number"]),b["block_id"]):b.get("normalized_text","")
                      for pg in reader._dataset(source)["pages"] for b in pg["blocks"]}
            owner=reader._unit_pages(source)
            selected=[]
            for item in profile.get("language_examples",[]):
                text=str(item.get("text") or "").strip()
                if not 6<=len(text)<=150 or not text.endswith((".","?")):continue
                for ref in item.get("evidence") or []:
                    key=(int(ref["page"]),ref["block"])
                    if (ref["graph"]==profile["source_graph"] and owner.get(key[0])==profile["unit"]
                            and physical.get(key,"").strip()==text):
                        selected.append((text,_row(source,ref["graph"],profile["unit"],key[0],key[1],text,"sentence_pattern")))
                        break
            objectives=[]
            for item in profile.get("learning_objectives",[]):
                for ref in item.get("evidence") or []:
                    key=(int(ref["page"]),ref["block"])
                    if (ref["graph"]==profile["source_graph"] and owner.get(key[0])==profile["unit"]
                            and physical.get(key)):
                        objectives.append(str(item.get("description_vi") or ""))
                        rows.append(_row(source,ref["graph"],profile["unit"],key[0],key[1],physical[key],"unit_objective_proof"))
                        break
            if objectives:lines.append("**Nội dung luyện tập theo mẫu câu trong sách:** "+" ".join(objectives))
            quiz=next((x for x in selected if x[0].endswith("?")),None)
            # This route is specifically "practice question WITHOUT answer".
            # Do not place a likely response to the open exercise immediately
            # above it, even if both are authentic sentences from the same
            # Unit. Prefer an independent teaching pattern and preserve
            # explicit worked-example requests in their own existing routes.
            quiz_text=quiz[0] if quiz else ""
            personal_quiz=bool(re.search(r"\b(?:you|your|yours)\b",quiz_text,re.I))
            stop={"what","which","where","when","why","how","do","does","did","is","are","was","were","a","an","the","you","your","to","in","of","can","could"}
            terms=set(re.findall(r"[a-z]+",quiz_text.casefold()))-stop
            def independent(item):
                text=item[0]
                if not text.endswith(".") or re.match(r"^(?:because|yes|no|sure|certainly)\b",text,re.I):return False
                if personal_quiz and re.match(r"^(?:i|my|we|our|i['’]m|we['’]re)\b",text,re.I):return False
                return not (terms and terms<=set(re.findall(r"[a-z]+",text.casefold())))
            choices=[x for x in selected if independent(x)]
            declarative=min(choices,key=lambda x:len(terms&set(re.findall(r"[a-z]+",x[0].casefold())))) if choices else None
            if declarative:
                lines.append("**Mẫu câu từ sách:** "+declarative[0]+f" (PDF trang {declarative[1]['page']}).")
                rows.append(declarative[1])
            if quiz:
                lines.append("**Một câu hỏi luyện tập (chưa đưa đáp án):** "+quiz[0]+f" (PDF trang {quiz[1]['page']}).")
                rows.append(quiz[1])
            else:lines.append("Mình chưa xác minh được câu hỏi luyện tập có nguồn cho Unit này.")
            return "\n\n".join(lines),rows,None if objectives and quiz else "partial_lexical_evidence"
        if req.kind=="question":
            from .learner_example_dialogue_v1 import SourceQuestion, pick_source_question, render_source_question
            spec=SourceQuestion(req.grade,source.volume,profile["unit"],req.translation,req.grammar)
            pages=profile["pdf_pages"]
            start,end=pages["start"],min(pages["exclusive_end"],1+pages.get("last_with_text",pages["exclusive_end"]-1))
            item=pick_source_question(spec,reader,source,profile["source_graph"],start,end)
            answer_text,source_rows,error,_=render_source_question(spec,item)
            return "\n".join(lines+[answer_text]),rows+source_rows,error
    if req.kind!="words":
        return "\n".join(lines),rows,None
    missing=bool(req.unsupported)
    if req.grade is None:
        from dataclasses import replace
        parts=[];allrows=[];missing=False
        for word,meaning,ipa in req.facets:
            hit=False
            for g in range(1,13):
                part,proof,err=answer(replace(req,grade=g,words=(word,),facets=((word,meaning,ipa),)),reader,graph,grounded_rows=grounded_rows)
                if proof and not err:
                    parts.append(part);allrows.extend(proof);hit=True;break
            if not hit:
                parts.append(f"Chưa xác minh được từ {word} trong nguồn sách.");missing=True
        return "\n".join(parts),allrows,"partial_lexical_evidence" if missing else None
    if not req.words:
        return "\n".join(lines+list(req.unsupported)),rows,"partial_lexical_evidence"
    units=req.units
    if not units:
        from .unit_lexical_facets_v1 import unit_wordlist_terms
        selected=set()
        target={normalize_headword(w) for w in req.words}
        for source,gph in _books(req,reader,graph):
            for f in sorted((reader.profiles_root/source.source_sha256).glob("unit-??.json")):
                try:
                    profile=json.loads(f.read_text("utf8"))
                    if profile.get("source_graph")!=gph: continue
                    words={normalize_headword(w["word"]) for w in unit_wordlist_terms(profile,root=reader.datasets_root,maximum=100)}
                    if target & words: selected.add(int(profile["unit"]))
                except (OSError,ValueError,KeyError,TypeError):continue
        units=tuple(sorted(selected))
    obtained=set()
    for unit in units:
        found,_=collect(LearningRequest("vocab",req.grade,req.volume,unit,True,True),
                        reader,selected_graph=graph)
        for word,wants_meaning,wants_ipa in (req.facets or tuple((term,True,True) for term in req.words)):
            entries=[r for r in found if normalize_headword(r.get("word",""))==normalize_headword(word)]
            if not entries and req.units and req.contextual_allowed and wants_meaning:
                from .contextual_gloss_additions_v1 import find_contextual_gloss
                entries=find_contextual_gloss(reader,req.grade,req.volume,unit,word,graph)
            if not entries and req.units:
                missing=True
                lines.append(f"- **{word} · Unit {unit}:** Chưa xác minh được trong bảng từ vựng của Unit này.")
            for row in entries:
                obtained.add(word)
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
                rendered=" · ".join(requested_parts) or "Từ đã xác minh; xem ví dụ sử dụng bên dưới"
                lines.append(f"- **{word} · Unit {unit}:** {rendered}. "
                             f"Nguồn: lớp {row['grade']}, tập {row['volume']}, {src}.")
                if row.get("kind")=="contextual_vocabulary":
                    lines.append(f"  - Nghĩa giải thích theo ngữ cảnh, không phải mục từ Wordlist in trong sách: {row['context_sentence']}")
                anchors=row.get("_anchors") or []
                out={k:v for k,v in row.items() if k!="_anchors"}
                # Only the requested facets are exposed in the answer/evidence.
                # Keep a separate, internal exact Wordlist record for an
                # explicitly contextual later turn, independent of facets.
                if grounded_rows is not None:
                    grounded_rows.append(dict(row,unit_number=str(unit)))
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
    if not req.units:
        for word in req.words:
            if word not in obtained:
                missing=True
                lines.append(f"- **{word}:** Chưa xác minh được trong lớp đã chọn.")
    return "\n".join(lines+list(req.unsupported)),rows,"partial_lexical_evidence" if missing else None
